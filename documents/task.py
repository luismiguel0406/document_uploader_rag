import logging
from tenacity import retry
from celery import shared_task
from .models import Document, DocumentFragment
from pdfminer.high_level import extract_text as fallback_extract_text
from docx import Document as DocxDocument
from .utils import fragment_text
from django.core.files import File
from pathlib import Path
from documentUploader.settings import BASE_DIR
from django.db import transaction
from django.conf import settings
from botocore.exceptions import ClientError
from botocore.config import Config
import boto3
import json
import pdfplumber
import io
import os


@shared_task(
    bind=True, 
    max_retries=5, 
    default_retry_delay=10,
    acks_late=True
)
def process_document_task(self, document_id, s3_key):
    try:

        document = Document.objects.get(id=document_id)

        s3_client= boto3.client('s3')
        s3_object = s3_client.get_object(Bucket=settings.AWS_STORAGE_BUCKET_NAME, Key=s3_key) if s3_key else None

        if not s3_object:
            logging.error(f"No S3 object found for document ID: {document_id}")
            return
        
        file_content = s3_object['Body'].read()
        document_name = s3_key.split('/')[-1].lower()  
        file_buffer = io.BytesIO(file_content)

        text=''
    
        if document_name.endswith('.pdf'):
            # Extract text from PDF
            with pdfplumber.open(file_buffer) as pdf:
                for page in pdf.pages:
                    text += page.extract_text() or ""
                    
                    # Extract tables from PDF
                    tables = page.extract_tables()
                    for table in tables:
                        text += "\n[begin_table]:\n"
                        for row in table:
                            clean_row = [str(cell).strip() if cell else "" for cell in row]
                            text += " | ".join(clean_row) + "\n"
                        text += "[end_table]\n\n"
             
            if not text.strip():
                text = fallback_extract_text(file_buffer)

        if document_name.endswith('.docx') or document_name.endswith('.doc'):

            # Extract text from docx
            docx_document = DocxDocument(file_buffer)
            for paragraph in docx_document.paragraphs:
                text += paragraph.text + "\n"

            # Extract tables from docx
            tables = docx_document.tables
            for table in tables:
                text += "\n[begin_table]:\n"
                for row in table.rows:
                    clean_row = [str(cell.text).strip() if cell.text else "" for cell in row.cells]
                    text += " | ".join(clean_row) + "\n"
                    text += "[end_table]\n\n"    

        fragments = fragment_text(text)
        if not fragments:
            return

        with transaction.atomic():    
            DocumentFragment.objects.filter(document=document).delete()

        bedrock_config = Config(
            tcp_keepalive=True,
            read_timeout=60,
        )    

        bedrock_client = boto3.client(service_name='bedrock-runtime', region_name='us-east-1', config=bedrock_config)
        model_id = "amazon.titan-embed-text-v2:0"

        fragments_to_create = []
     
        for i, fragment in enumerate(fragments):
            input_text = (
                f"Document: {document.title}\n"
                f"Fragment: {i+1}/{len(fragments)}\n"
                f"Content:\n{fragment}"
            )

            native_request = {"inputText": input_text}
            response = bedrock_client.invoke_model(
                modelId=model_id,
                body=json.dumps(native_request)
            )

            model_response = None
            model_response = json.loads(response['body'].read())                   
       
            if not model_response:
                raise Exception(f"Failed to get embedding from Bedrock for document ID: {document_id}, fragment {i+1}. Skipping this fragment.")
                
            embedding = model_response['embedding']

            fragments_to_create.append(
                DocumentFragment(
                    document=document,
                    text_content=input_text,
                    vector_embedding=embedding
                )
            )

        if fragments_to_create:
            with transaction.atomic():
                DocumentFragment.objects.bulk_create(fragments_to_create)
                document.is_processed = True
                document.save(update_fields=['is_processed'])
                logging.info(f"Created {len(fragments_to_create)} fragments for document ID: {document_id}")

    except ClientError as e:
        if e.response['Error']['Code'] in ['ThrottlingException', 'TooManyRequestsException']:
            logging.warning(f"⏳ Bedrock satured, retrying task for document ID: {document_id}...")
            raise retry(exc=e)
    
    except Exception as e:
        logging.error(f"Error processing document with ID: {document_id}. Error: {e}")
        raise e


@shared_task
def massive_process_documents_from_local_task():
    try:
        document_to_upload_folder = Path(BASE_DIR / 'files/documents')
        document_list = os.listdir(document_to_upload_folder)
        document_counter = 0

        for document_name in document_list:
            document_path = document_to_upload_folder / document_name

            if document_name.lower().endswith('.doc') or document_name.lower().endswith('.docx'):
                with open (document_path, 'rb') as f:
                    file_to_upload = File(f, name=document_name)

                    new_document = Document.objects.create(
                        title=document_name,
                        file=file_to_upload
                    )

                process_document_task.delay(new_document.id)
                document_counter += 1

        logging.info(f"Enqueued documents: {document_counter}")
        
    except Exception as e:
        logging.error(f"Massive uploading failed. {str(e)}")


@shared_task
def massive_process_documents_from_S3_task():
    """
    This task retrieves documents from an S3 bucket, checks if they already exist in the database,
    and if not, creates a new Document instance and enqueues a processing task for it.
    """
    try:
        s3_client = boto3.client('s3')

        paginator = s3_client.get_paginator('list_objects_v2')
        pages = paginator.paginate(Bucket=settings.AWS_STORAGE_BUCKET_NAME, Prefix='documents/')
        
        document_counter = 0

        for page in pages:
            if 'Contents' not in page:
                continue

            for obj in page['Contents']:
                key = obj['Key']
                document_name = key.split('/')[-1]  

                if not document_name.lower().endswith('.doc') and not document_name.lower().endswith('.docx'):
                    continue

                exists = Document.objects.filter(title=document_name).exists()
                if not exists:
                    new_document = Document.objects.create(
                        title=document_name,
                        file=key 
                    )

                    process_document_task.delay(new_document.id, key)
                    document_counter += 1
                else:
                    logging.info(f"Document with title '{document_name}' already exists. Skipping.")
               
        logging.info(f"Enqueued documents: {document_counter}")
        
    except Exception as e:
        logging.error(f"Massive processing failed. {str(e)}")




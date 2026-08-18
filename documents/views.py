from django.http import JsonResponse, HttpResponse
from .task import process_document_task
from .models import  DocumentFragment, Document
from pgvector.django import L2Distance
from botocore.exceptions import ClientError, BotoCoreError
from botocore.config import Config
from .utils import get_token_msal, list_recursive_folders
from django.conf import settings
from django.views.decorators.csrf import csrf_exempt
import hmac
import logging
import json
import boto3
import requests


def _authorized(request) -> bool:
    header = request.META.get("HTTP_AUTHORIZATION", "")
    prefix = "Bearer "
    if not header.startswith(prefix):
        return False
    presented = header[len(prefix):].strip()
    # constant-time compare to avoid timing attacks
    return hmac.compare_digest(presented, settings.API_TOKEN)

@csrf_exempt
def process_documents(request):
    if not _authorized(request):
        return JsonResponse({"error": "Unauthorized"}, status=401)

    if request.method == "POST":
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

            return JsonResponse(
                {
                    "message": f"{document_counter} documents enqueued."
                }, status=200
            )
        
        except Exception as e:
            return JsonResponse({"error": str(e)}, status=500)



@csrf_exempt       
def ask_for_information(request):

    if not _authorized(request):
        return JsonResponse({"error": "Unauthorized"}, status=401)

    if request.method == "POST":
        try:     
            data = json.loads(request.body)
            question = data.get("question", "")

            if not question.strip():
                return JsonResponse({"error": "Question is required."}, status=400)

            # Configure the Bedrock client with retry settings
            bedrock_config = Config(
                retries={
                    'max_attempts': 5,
                    'mode': 'adaptive'
                }
            )
            
            bedrock_client = boto3.client(service_name='bedrock-runtime', region_name='us-east-1', config=bedrock_config)
            model_id = "amazon.titan-embed-text-v2:0"
            native_request = {"inputText": question}
            response = bedrock_client.invoke_model(
                modelId=model_id,
                body=json.dumps(native_request)
            )
            model_response= json.loads(response['body'].read())
            question_embedding = model_response['embedding']
        
            fragments = DocumentFragment.objects.order_by(
                L2Distance('vector_embedding', question_embedding)
            )[:3]

            context = "\n\n".join([fragment.text_content for fragment in fragments])

            bedrock_agent_runtime = boto3.client(service_name="bedrock-agent-runtime", region_name='us-east-1', config=bedrock_config)
            agent_response = bedrock_agent_runtime.invoke_agent(
                agentId=settings.AGENT_ID,
                agentAliasId=settings.AGENT_ALIAS_ID,
                sessionId=settings.SESSION_ID,
                inputText=question,
                sessionState={
                    "promptSessionAttributes": {
                        "context": context
                    },
                }            
            )

            completion_text = ""
            for event in agent_response.get("completion", []):
                if "chunk" in event:

                    chunk_data = event["chunk"]["bytes"].decode("utf-8")
                    completion_text += chunk_data

            return HttpResponse(
                        completion_text,
                        content_type="text/plain; charset=utf-8",
                        status=200
                    )

        except (Exception, ClientError, BotoCoreError) as e:
            return JsonResponse({"error": str(e)}, status=500)  


def list_and_download_documents(request):
    try:
        if not _authorized(request):
            return JsonResponse({"error": "Unauthorized"}, status=401)

        token = get_token_msal()

        headers= {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json"
        }

        url_site = f"https://graph.microsoft.com/v1.0/sites?search={settings.SITE_NAME}"
        site_response = requests.get(url_site, headers=headers).json()

        if not site_response.get("value"):
            return JsonResponse({"Site wasn't found or permission 'Sites.Read.All' is not in a valid status."}, status=500)
                     
        site_id = site_response["value"][0]["id"]
        print(f"Connection successfuly: {site_response['value'][0]['displayName']}")
        
        url_drive = f"https://graph.microsoft.com/v1.0/sites/{site_id}/drive"
        drive_response = requests.get(url_drive, headers=headers).json()
        drive_id = drive_response["id"]

        #URL_TARGET_FOLDER="Info Central/CTA-Products/PAD - iPad and Tablet" 
        URL_TARGET_FOLDER="Info Central/CTA-Products/ADD - Add-ons" 
        url_target = f"https://graph.microsoft.com/v1.0/drives/{drive_id}/root:/{URL_TARGET_FOLDER}"
        target_response = requests.get(url_target, headers=headers).json()

        if "folder" not in target_response:
            return JsonResponse({"error": "The specified path is not valid."}, status=500)

        target_folder_id = target_response["id"]
        target_folder_name = target_response["name"]

        list_recursive_folders(drive_id=drive_id, item_id=target_folder_id, root_path=target_folder_name, headers=headers)
        
        return JsonResponse({"message": "Documents listed and downloaded successfully"}, status=200)

    except Exception as e:
        return JsonResponse({"error": f"str{e}"}, status=500)      


def upload_single_document(request):
    if not _authorized(request):
        return JsonResponse({"error": "Unauthorized"}, status=401)

    if request.method =="POST":
        try:    
            data = json.loads(request.body)

            file = request.FILES.get('file')
            title = data.get('title', file.name if file else 'no_name')

            new_document = Document.objects.create(
                title=title,
                file=file
            )

            process_document_task.delay(new_document.id)

            return JsonResponse({
                "message": "Document processed successfully", 
                "document_id": new_document.id
            }, status=201)


        except Exception as e:
            return JsonResponse({"error": str(e)}, status=500)


    
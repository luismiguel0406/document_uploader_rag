import os
import requests
import re
from langchain_text_splitters import RecursiveCharacterTextSplitter
from msal import ConfidentialClientApplication


def fragment_text(raw_text):
    """
    Fragment the raw text into smaller pieces using RecursiveCharacterTextSplitter.
    """
    text_splitter = RecursiveCharacterTextSplitter(
        chunk_size=1000,
        chunk_overlap=200,
        length_function=len,
        separators=[
            "\n\n", 
            "\n", 
            " ", 
            "",
            ".",
            ",",
            "\u200b",  # Zero-width space
            "\uff0c",  # Fullwidth comma
            "\u3001",  # Ideographic comma
            "\uff0e",  # Fullwidth full stop
            "\u3002",  # Ideographic full stop
        ]
    )
    fragments = text_splitter.split_text(raw_text)
    return fragments


def list_recursive_folders(drive_id, item_id, root_path, headers):

    REGEX_FILTER_FOLDER = re.compile(r'^ad([-_ ]?copy)?$|^copy$', re.IGNORECASE)
    REGEX_FILTER_FILE = re.compile(r'\.docx?$', re.IGNORECASE)
  
    endpoint_for_children = f"https://graph.microsoft.com/v1.0/drives/{drive_id}/items/{item_id}/children"

    children_response = requests.get(endpoint_for_children, headers=headers).json()
    resultados_csv=[]
   
    if "value" in children_response:
        for item in children_response["value"]:
            
            if "folder" in item:
                current_path = f"{root_path}/{item['name']}"
                
                if REGEX_FILTER_FOLDER.match(item["name"]):

                    print(f"\n[Folder Detected] -> {current_path}")
                    resultados_csv.append({
                        "Type": "Folder",
                        "Name": item["name"],
                        "SharePointPath": current_path,
                        "Action": "Scanned to download"
                    })
                    
                    # Scan files inside this folder
                    url_files = f"https://graph.microsoft.com/v1.0/drives/{drive_id}/items/{item['id']}/children"
                    files_response = requests.get(url_files, headers=headers).json()
                    
                    if "value" in files_response:
                        for file in files_response["value"]:
                            # Validation: File must be one with extension .doc or .docx 
                            if "file" in file and REGEX_FILTER_FILE.search(file["name"]):
                                print(f"   -> Downloading Word file: {file['name']}...")
                                
                                url_download = f"https://graph.microsoft.com/v1.0/drives/{drive_id}/items/{file['id']}/content"
                                desktop_path = os.path.join(os.path.expanduser("~"), "OneDrive - CTA Digital", "Desktop")
                                download_path = os.path.join(desktop_path, "Descargas_SharePoint")
                                file_local_path = os.path.join(download_path, file["name"])
                                
                                # Download bytes of the file
                                file_response = requests.get(url_download, headers=headers)
                                if file_response.status_code == 200:
                                    with open(file_local_path, "wb") as f:
                                       f.write(file_response.content)
                                    print(f"   ✅ Saved in: {file_local_path}")
                                else:
                                    print(f"   ❌ Error HTTP downloading {file['name']}")

                else:
                    print(f"[Passing through] -> {current_path}")
                
                # Keep going down through folders
                list_recursive_folders(drive_id, item["id"], current_path, headers)


def get_token_msal():
    """ Get token from Azure AD with MSAL (Official microsoft library) """
    TENANT_ID = os.getenv("AZURE_TENANT_ID_RECURSIVE_SEARCH_FOLDER_APP")
    AUTHORITY_URL = f"https://login.microsoftonline.com/{TENANT_ID}"
    CLIENT_ID = os.getenv("AZURE_CLIENT_ID")
    CLIENT_SECRET = os.getenv("AZURE_CLIENT_SECRET")

    app = ConfidentialClientApplication(
        client_id=CLIENT_ID,
        client_credential=CLIENT_SECRET,
        authority=AUTHORITY_URL
    )
    SITE_SCOPE_GLOBAL_MGRAPH = ["https://graph.microsoft.com/.default"]

    result = app.acquire_token_for_client(scopes=SITE_SCOPE_GLOBAL_MGRAPH)

    if "access_token" in result:
        return result["access_token"]
    else:
        raise Exception (f"We couldn't get the token, try again")

   
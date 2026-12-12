# Cấu hình Google Cloud cho OCR

Mục lục:
- [Tạo project](#tao-project)
- [Bật Google Drive API](#bat-drive-api)
- [Tạo OAuth client](#tao-oauth-client)
- [Publish app](#publish-app)
- [Upload credentials.json](#upload-credentials)

<a id="tao-project"></a>
## Tạo project

1. Go to https://console.cloud.google.com/welcome/new
2. Ctrl + O (Open project picker/ Select a Project).
3. Select an existing project or Create new project (recommended)
4. Project name (eg. `colab-ocr`). Edit Project-ID if you want (eg. `colab-ocr-500612`).
5. Create

<a id="bat-drive-api"></a>
## Bật Google Drive API

1. / (Search)
2. **"Google Drive API"** --> **Enable**

<a id="tao-oauth-client"></a>
## Tạo OAuth client

1. Credentials (Create Credentials)
2. Choose **"User data"** (Data belonging to a Google user, like their email address or age. User consent required. This will create an OAuth client.)
3. App information: App name (eg. my-ocr-tool)
4. Scopes: Next
5. **OAuth Client ID (Required):** Desktop app
6. Name: (anything, eg. `my-ocr-tool-desktop-app`) --> Create
7. **Download your credentials** and save as `credentials.json`.

<a id="publish-app"></a>
## Publish app

1. OAuth consent screen --> Audience --> **Publish app**
2. Now done!

<a id="upload-credentials"></a>
## Upload credentials.json

1. Upload your `credentials.json` file to the `AutoVSF/ytvsf-colab/` folder on Google Drive (or you can upload directly on the cell below)
2. If this is the first time you run the tool, it will ask you to authenticate via a link.

Nếu cell báo thiếu `credentials.json`: kiểm tra đúng tên file `credentials.json` và đúng thư mục `AutoVSF/ytvsf-colab/` trên Drive.

# OpenSolen Router Sidecar (FreeLLMAPI)

OpenSolen delegates LLM routing, provider failover, and free-tier model catalogs to a local **FreeLLMAPI** sidecar running on `http://localhost:3001/v1`.

## 1. Clone FreeLLMAPI (Windows PowerShell)

```powershell
cd D:\Projects\OpenSolen\router
git clone https://github.com/tashfeenahmed/freellmapi.git
cd freellmapi
```

## 2. Generate `ENCRYPTION_KEY` & Create `.env`

Copy `D:\Projects\OpenSolen\router\env.example` into `D:\Projects\OpenSolen\router\freellmapi\.env` and populate a 64-character hex `ENCRYPTION_KEY`:

```powershell
Copy-Item ..\env.example .env

# Generate a cryptographically random 64-hex-char key with Node 20+
$key = node -e "console.log(require('crypto').randomBytes(32).toString('hex'))"

(Get-Content .env) -replace 'replace-with-64-hex-chars', $key | Set-Content .env
```

Verify `.env` contains:

```env
PORT=3001
HOST_BIND=127.0.0.1
ENCRYPTION_KEY=<your-64-hex-char-key>
FREELLMAPI_CONTEXT_HANDOFF=on_model_switch
```

## 3. Run FreeLLMAPI

### Option A: Node 20+

```powershell
cd D:\Projects\OpenSolen\router\freellmapi
npm install
npm run build
npm start
```

### Option B: Docker Compose

```powershell
cd D:\Projects\OpenSolen\router\freellmapi
docker compose up -d --build
```

## 4. Connect to OpenSolen Backend

Once FreeLLMAPI is running on port `3001`:
1. Add your provider API keys and create a client API key in FreeLLMAPI.
2. Copy `D:\Projects\OpenSolen\backend\env.example` to `D:\Projects\OpenSolen\backend\.env` and set `FREELLMAPI_API_KEY` to your generated key.
3. Verify health by calling `GET /api/health` on the OpenSolen backend (`http://127.0.0.1:8080`).

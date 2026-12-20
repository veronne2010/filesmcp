# FilesMCP

Server MCP semplice per esporre **file generici** (qualsiasi tipo) tramite MCP + una piccola UI web per upload/gestione.

Ispirato a [veronne2010/fit-mcp](https://github.com/veronne2010/fit-mcp), ma senza logica FIT/meteo: qui il focus è solo sui file.

## Cosa fa

- **MCP HTTP** su `/mcp` (Streamable HTTP, stateless) con tool per:
  - elencare file (`files_list`)
  - leggere metadati (`file_info`)
  - leggere contenuto testo (`file_read_text`, paginato)
  - leggere contenuto binario piccolo in base64 (`file_read_base64`)
  - caricare file piccoli via MCP (`file_import_base64`)
  - cancellare file (`file_delete`)
  - chiedere all'utente di caricare un file mancante (`request_file`)
  - vedere/annullare richieste (`requests_list`, `request_cancel`)
- **UI web** su `/` per:
  - caricare file (drag & drop)
  - vedere/eliminare/scaricare file
  - vedere le richieste file create dall'agente e soddisfarle caricando il file
- **Storage locale su cartella** (`filesmcp_data/` di default), facile da montare come volume.

## Tool MCP

| Tool | Scopo |
|---|---|
| `storage_info` | Info storage e contatori |
| `files_list(query?, limit?)` | Elenco file |
| `file_info(file_id)` | Metadati file |
| `file_read_text(file_id, offset?, max_chars?)` | Legge testo (paginato) |
| `file_read_base64(file_id)` | Contenuto base64 (file piccoli, <=5MB) |
| `file_import_base64(name, data_base64, notes?)` | Upload file piccolo via MCP |
| `file_delete(file_id)` | Elimina file |
| `request_file(title, description?, suggested_name?)` | Crea richiesta file per l'utente |
| `requests_list(status?)` | Elenca richieste (`pending/fulfilled/cancelled`) |
| `request_cancel(request_id)` | Annulla richiesta |

## Avvio rapido

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

export MCP_TOKEN="metti-un-token-lungo-a-caso"
export FILESMCP_DATA="./filesmcp_data"   # opzionale, default ./filesmcp_data
export HOST="127.0.0.1"                   # opzionale
export PORT="8000"                        # opzionale

python -m files_mcp.server
```

Poi apri `http://127.0.0.1:8000/`, inserisci il token e carica i file.

## Collegare un client MCP

### URL diretto (token nel path, comodo per client senza header custom)
```text
http://127.0.0.1:8000/mcp/<MCP_TOKEN>
```

### Header Authorization
```text
URL: http://127.0.0.1:8000/mcp
Header: Authorization: Bearer <MCP_TOKEN>
```

### Claude Code
```bash
claude mcp add --transport http files-mcp http://127.0.0.1:8000/mcp --header "Authorization: Bearer <MCP_TOKEN>"
```

## Flusso "agente chiede un file"

1. L'agente chiama `request_file(title="Contratto PDF", description="Serve il contratto firmato")`.
2. La richiesta appare nella UI web (sezione "Richieste file dall'agente").
3. L'utente carica il file dalla UI dentro quella richiesta.
4. L'agente trova il file con `requests_list(status="fulfilled")` o `files_list()` e lo legge con `file_read_text` / `file_read_base64`.

## Variabili d'ambiente

| Variabile | Obbligatoria | Default | Descrizione |
|---|---:|---|---|
| `MCP_TOKEN` | sì | - | Token per proteggere UI/API/MCP |
| `FILESMCP_DATA` | no | `./filesmcp_data` | Cartella storage |
| `HOST` | no | `127.0.0.1` | Bind host |
| `PORT` | no | `8000` | Porta |

## Note

- Autenticazione semplice a token condiviso (adatto a uso personale/self-hosted).
- Lo storage è una cartella locale: su deploy serverless effimero i file non persistono; per produzione usa un volume persistente/VPS.
- `file_read_text` è paginato per evitare risposte enormi; per binari usa `file_read_base64` (limite 5MB) o scarica dalla UI.
- Nessun filtro per tipo file: puoi caricare qualunque estensione/formato.

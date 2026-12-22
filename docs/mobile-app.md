# App Móvel Cortex - Decisões e Planejamento

## Decisões Travadas

### 1. Stack
- **Framework:** React Native + Expo
- **Dados locais:** SQLite (expo-sqlite)
- **Sync:** Bidirecional via HTTP
- **Rede:** Tailscale (VPN P2P privada)
- **Distribuição:** APK direto (sem Play Store)
- **Fonte da verdade:** PC é master

### 2. Auth do PC
**Decisão: QR Code (B)**

- PC mostra QR code na tela
- Celular escaneia via expo-camera
- Troca por token JWT
- Token salvo no celular (expo-secure-store)
- Token pode ser revogado no PC

**Razão:** Melhor UX, Tailscale + token = dupla proteção

### 3. Push Notifications
**Decisão: Firebase Cloud Messaging (A)**

- Configurar FCM no projeto Expo
- PC envia push via FCM quando há briefing/alertas
- Economiza bateria vs polling
- Aceitável tráfego pelo Google

**Razão:** Padrão da indústria, melhor UX

### 4. Sync Bidirecional
**Decisão: Dados + Eventos (B)**

**Sincroniza:**
- ✅ Notas
- ✅ Inbox
- ✅ Lembretes
- ✅ Ideias
- ✅ Finanças
- ✅ Eventos de calendário (via pull)

**Não sincroniza:**
- ❌ Alarmes (são locais do celular)
- ❌ Chat history (fica no PC)
- ❌ Memória episódica (fica no PC)

**Razão:** Chat e memória são volumosos, celular só vê chat ativo

## Arquitetura de Sync

### Modelo de Dados

**Tabela sync_queue (celular):**
```sql
CREATE TABLE sync_queue (
    id TEXT PRIMARY KEY,
    op_type TEXT NOT NULL,  -- create/update/delete
    table_name TEXT NOT NULL,
    payload TEXT NOT NULL,   -- JSON
    created_at TEXT NOT NULL,
    synced_at TEXT
);
```

**Tabela sync_log (PC):**
```sql
CREATE TABLE sync_log (
    id TEXT PRIMARY KEY,
    op_type TEXT NOT NULL,
    table_name TEXT NOT NULL,
    payload TEXT NOT NULL,
    applied_at TEXT NOT NULL,
    source TEXT NOT NULL  -- 'mobile' ou 'pc'
);
```

**Tabela sync_state (celular):**
```sql
CREATE TABLE sync_state (
    table_name TEXT PRIMARY KEY,
    last_sync_timestamp TEXT NOT NULL
);
```

### Rotas HTTP (PC)

```python
# POST /auth/qr-code
# Gera QR code com token JWT

# POST /auth/verify
# Celular envia token, PC valida e retorna config

# POST /sync/push
# Celular envia ops pendentes em lote
# PC aplica, retorna confirmação

# GET /sync/pull?since=TIMESTAMP
# PC retorna mudanças desde timestamp

# GET /sync/status
# Retorna versão, últimas mudanças, health
```

### Algoritmo de Sync

**No celular (push):**
1. Seleciona ops com `synced_at IS NULL`
2. Envia em batch via `POST /sync/push`
3. PC aplica cada op
4. PC retorna `{accepted: [id1, id2], rejected: [{id, reason}]}`
5. Celular marca accepted como synced, rejeitados ficam pendentes

**No celular (pull):**
1. Para cada tabela, lê `last_sync_timestamp` de `sync_state`
2. Faz `GET /sync/pull?since=TIMESTAMP`
3. PC retorna ops daquele período
4. Celular aplica no SQLite local
5. Atualiza `last_sync_timestamp`

**Resolução de conflitos:**
- Last-write-wins (timestamp mais recente vence)
- Delete propaga sempre (PC ganha)
- IDs diferentes + conteúdo igual → fica os dois

### Offline Behavior

**Celular offline:**
- Fila acumula em `sync_queue`
- App funciona normalmente
- Notificação: "X mudanças pendentes de sync"
- Quando conecta → sync automático

**PC offline:**
- Celular não consegue push/pull
- Fila acumula
- App funciona normalmente
- Quando PC online → sync automático

### Retry e Backoff

- Retry com backoff exponencial: 5s, 10s, 30s, 1min, 5min, 15min
- Máximo 15 tentativas → desiste e notifica usuário
- Sync em background (expo-task-manager)

## Roadmap

### Fase 1 — Base Offline (5-7 dias)
- Setup Expo + TypeScript
- SQLite local + migrations
- Telas: Hoje, Alarmes, Inbox, Notas, Config
- Alarmes com expo-notifications
- Captura texto/voz
- Design system
- Build APK

### Fase 2 — Sync (4-5 dias)
- Tabela sync_log no PC
- Rotas /sync/* no servidor
- sync_queue no celular
- Sync engine com retry
- Auth via QR code
- Indicador de status

### Fase 3 — Chat + Voz (4-5 dias)
- Tela Chat com SSE
- Botão microfone
- Resposta TTS
- Histórico de sessões

### Fase 4 — Polimento (3-4 dias)
- Push via FCM
- Widget home
- Share extension
- Câmera → inbox
- Onboarding
- Backup local

**Total: 16-21 dias**

## Alarme Que Insiste (Nível 1)

### Como Funciona

1. Usuário cria alarme: "cortex, me acorda às 7h"
2. Scheduler dispara no horário
3. Toca som + fala: "Bom dia, Nana. São 7h. Levante."
4. Usuário precisa clicar "Estou de pé" na UI web
5. Se não clicar em 60s, repete: "Ainda deitada? Levante."
6. Repete a cada 60s, tom mais firme
7. Limite: 15 tentativas (15 min)
8. Se não levantar → para e loga que ignorou

### Implementação

**Nova tabela persistent_alarms:**
```sql
CREATE TABLE persistent_alarms (
    id TEXT PRIMARY KEY,
    time TEXT NOT NULL,
    label TEXT,
    attempts INTEGER DEFAULT 0,
    max_attempts INTEGER DEFAULT 15,
    interval_seconds INTEGER DEFAULT 60,
    completed_at TEXT,
    skipped_at TEXT,
    created_at TEXT NOT NULL
);
```

**Fluxo:**
1. Criar alarme → insere em `persistent_alarms`
2. Scheduler verifica a cada minuto
3. Se `time` <= agora e `completed_at IS NULL`:
   - Toca som + fala via TTS
   - Incrementa `attempts`
   - Se `attempts >= max_attempts` → marca como skipped
   - Se usuário clicou "Estou de pé" → marca como completed
4. Notificação desktop via system.notify

**Tool:**
```python
class PersistentAlarmSet(BaseTool):
    name = "alarm.persistent_set"
    description = "Cria alarme que insiste até você confirmar que está de pé"
    schema = {
        "time": {"type": "string", "description": "Horário (HH:MM)"},
        "label": {"type": "string", "description": "Label"},
    }
```

## Alarme com Verificação de Atividade (Nível 2)

### Como Funciona

Além do botão, verifica atividade:
- Teclado/mouse (xinput)
- Webcam (movimento)
- Microfone (voz "estou acordada")

### Implementação

**Detectores:**
```python
class ActivityDetector:
    def check_keyboard_mouse(self) -> bool:
        # xinput monitor para ver movimento nos últimos 30s

    def check_webcam(self) -> bool:
        # cv2 detecta movimento na webcam

    def check_microphone(self) -> bool:
        # Detecta fala com Vosk/Whisper
```

**Fluxo modificado:**
1. Toca às 7h
2. Verifica atividade:
   - Botão clicado? → para
   - Mouse/teclado ativo? → para
   - Webcam movimento? → para
   - Microfone fala? → para
3. Se nada → repete em 60s

**Tool:**
```python
class ActivityCheckTool(BaseTool):
    name = "system.check_activity"
    description = "Verifica se há atividade no PC (mouse, teclado, webcam, microfone)"
    schema = {}
```

## Próximos Passos

1. ✅ Decisões travadas
2. ⏳ Preparar servidor Cortex para sync
3. ⏳ Criar estrutura de documentação do app
4. ⏳ Implementar alarme nível 1
5. ⏳ Implementar verificação de atividade nível 2

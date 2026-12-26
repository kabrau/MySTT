# MyStt

Ditado por voz para Windows e Linux: clique (ou aperte um atalho), fale, e o texto **revisado** cai na sua área de transferência pronto para `Ctrl+V` em qualquer programa.

Transcrição com **Whisper** e revisão com **LLM** — os dois pela [OpenRouter](https://openrouter.ai). O app vive na **bandeja do sistema**, não ocupa a barra de tarefas e não usa nenhum serviço além da API que você configurar.

![Painel do MyStt](docs/painel.png)

---

## Índice

- [O que ele faz](#o-que-ele-faz)
- [Como funciona](#como-funciona)
- [Requisitos](#requisitos)
- [Instalação](#instalação)
- [Uso no dia a dia](#uso-no-dia-a-dia)
- [Configurações](#configurações)
- [Modelos, preços e latência](#modelos-preços-e-latência)
- [Estrutura do projeto](#estrutura-do-projeto)
- [Arquitetura](#arquitetura)
- [Robustez](#robustez)
- [Solução de problemas](#solução-de-problemas)
- [Limitações](#limitações)
- [Desenvolvimento](#desenvolvimento)
- [Privacidade](#privacidade)
- [Licença](#licença)

---

## O que ele faz

| Recurso | Descrição |
| --- | --- |
| 🎤 **Botão flutuante** | Microfone no canto inferior direito da tela, sempre no topo, arrastável. |
| ⌨️ **Atalho global** | Padrão `Ctrl + Shift + Enter`; funciona com o app sem foco. Se a combinação estiver ocupada, cai automaticamente para outra livre. |
| 🗂️ **Bandeja do sistema** | Ícone perto do relógio com menu (abrir painel, gravar, configurações, copiar último texto, sair). |
| 💬 **Painel** | Janela compacta com botão grande, medidor de nível, status e prévia do último texto. Sem barra de título do sistema e sem botão na barra de tarefas. |
| ✍️ **Revisão com IA** | Corrige pontuação/acentuação e remove "ééé", "hã", repetições — mantendo o sentido e termos técnicos. |
| 📋 **Cópia automática** | Todo resultado vai para o clipboard; opcionalmente, cola sozinho no app que estava em foco. |
| 🔀 **Modelos livres** | Qualquer modelo de transcrição ou de chat da OpenRouter, com preço na tela e teto de preço configurável. |
| 📊 **Preços e latência** | Tabela com entrada/saída em US$/M tokens e latência medida de verdade pelo próprio app. |
| 🌐 **Idioma configurável** | Código ISO (`pt`, `en`, `es`…) ou `auto` para detectar. |
| 🚀 **Início automático** | Registro por usuário (sem admin), com opção para ligar/desligar nas configurações. |
| 🛡️ **Resiliência** | Backup do `config.json`, fallback para o texto bruto se a IA falhar, instância única, log de erros. |

---

## Como funciona

```
 microfone (16 kHz mono, WAV)
        │
        ▼
 OpenRouter  POST /api/v1/audio/transcriptions     →  Whisper  →  texto bruto
        │
        ▼
 OpenRouter  POST /api/v1/chat/completions         →  LLM     →  texto revisado
        │
        ▼
 clipboard  (+ Ctrl+V opcional no app anterior)
```

Se a etapa de revisão falhar (modelo fora do ar, sem crédito, timeout), o app **copia o texto bruto** e avisa — você nunca perde o que falou.

---

## Requisitos

- **Windows 10 ou 11**, ou **Linux com sessão X11** (testado no Pop!_OS 22.04 com GNOME).
- **Python 3.10+** (no Windows, com `python` no `PATH`; no Linux, o do sistema).
- Uma **API Key da OpenRouter** (`sk-or-v1-...`) com alguns dólares de crédito.
- Microfone.

Custo de referência: `whisper-large-v3-turbo` ≈ **US$ 0,0002 por minuto** de áudio (≈ US$ 0,012/hora) e a revisão com um LLM barato custa **fração de centavo** por gravação.

---

## Instalação

### Windows

1. **Duplo clique em `Instalar.bat`.**
   - cria/atualiza o `.venv`;
   - garante o `pip` e instala as dependências;
   - registra o MyStt para abrir junto com o Windows;
   - inicia o app no final.
2. Na primeira vez, a janela de **Configurações** abre sozinha: cole a **API Key** da OpenRouter e clique em **Salvar**.
   - A chave sai em <https://openrouter.ai/keys> (aparece uma única vez).
   - Créditos em <https://openrouter.ai/credits>.
3. Alternativa sem abrir o app: copie `.env.example` para `.env` e coloque `OPENROUTER_API_KEY=...`.

Para desfazer o início automático: **`Desinstalar.bat`** (ou desmarque a opção no ⚙).

> Não é necessário administrador: tudo é por usuário (`HKCU`).

### Linux

```bash
./instalar.sh
```

- instala os pacotes do sistema que faltarem (Ubuntu/Debian/Pop!_OS, pede `sudo`): `python3-tk`, `python3-venv`, `python3-gi`, `gir1.2-ayatanaappindicator3-0.1`, `libportaudio2` e `xclip`;
- cria o `.venv` e instala as dependências;
- cria o atalho no menu de aplicativos e o início automático (`~/.config/autostart/mystt.desktop`);
- inicia o app.

Depois, abra pelo menu de aplicativos ou com `.venv/bin/python main.py`. Para remover o início automático e o atalho do menu: `./desinstalar.sh`.

Diferenças em relação ao Windows:

- O microfone é o padrão do sistema; troque a entrada nas configurações de som.
- Em terminais, a colagem automática usa `Ctrl+Shift+V`.
- Os bipes têm volume próprio (início 35%, parada 20%, texto pronto 6%, cancelamento e erro 30%), definido nas chamadas de `_beep_async` em `mystt/app.py`. Eles começam com 0,25 s de silêncio, para dar tempo de a placa de som sair da suspensão.
- No GNOME, o ícone da bandeja depende da extensão AppIndicator (já vem no Ubuntu e no Pop!_OS).

---

## Uso no dia a dia

| Ação | Como |
| --- | --- |
| **Gravar** | clique no microfone flutuante **ou** `Ctrl + Shift + Enter` (ou o atalho que você configurar) |
| **Parar e transcrever** | clique de novo / mesmo atalho |
| **Colar** | `Ctrl + V` (ou deixe o "colar automático" ligado) |
| **Abrir o painel** | duplo clique no ícone da bandeja, ou botão direito no microfone → *Abrir painel*, ou atalho **MyStt** na Área de Trabalho |
| **Esconder o painel** | **✕** no painel (o app continua rodando na bandeja) |
| **Encerrar o app** | botão direito na bandeja/microfone → **Sair** |
| **Copiar de novo o último texto** | botão direito → *Copiar último texto* (ou o botão **Copiar** no painel) |
| **Cancelar uma gravação** | `Esc` com o painel em foco, ou o botão **✕** ao lado de "Parar" |

![Gravando](docs/painel-gravando.png)

Atalhos com o painel em foco: `Espaço`/`F9` grava e para · `Esc` cancela.

---

## Configurações

![Configurações](docs/configuracoes.png)

| Campo | Para que serve |
| --- | --- |
| **API Key da OpenRouter** | Sua chave (`sk-or-v1-...`). Fica salva localmente em `config.json`. |
| **Microfone** | Dispositivo de entrada; "Padrão do sistema" costuma ser o certo. |
| **Modelo de transcrição** | Qualquer ID de modelo de transcrição da OpenRouter. **Atualizar lista** baixa o catálogo ao vivo. |
| **Idioma** | Código ISO (`pt`, `en`, `es`, …) ou `auto`. Aceita até `Português`. |
| **Ajustar com IA** | Liga/desliga a revisão do texto. Se falhar, o texto bruto é copiado. |
| **Modelo de ajuste (LLM) + prompt** | Qualquer modelo de chat + as instruções de revisão (prompt editável). |
| **Preços e latência…** | Abre a tabela de LLMs com preço de entrada/saída e latência medida. |
| **Limite de preço** | Teto em US$/milhão de tokens de **entrada** (padrão **0,15**). Modelos acima não aparecem na lista; se você digitar um, o app avisa em âmbar. |
| **Atalho global** | Liga/desliga e **Capturar…** grava a combinação pressionada. |
| **Mostrar botão flutuante** | Liga/desliga o microfone no canto da tela. |
| **Mostrar ícone na bandeja** | Liga/desliga o ícone perto do relógio. |
| **Abrir o painel ao iniciar** | Se desmarcado, o app começa só com bandeja + botão flutuante. |
| **Colar automaticamente** | Além de copiar, envia `Ctrl+V` no último app externo em foco. |
| **Iniciar com o sistema** | Cria/remove a entrada `HKCU\...\Run` (Windows) ou `~/.config/autostart/mystt.desktop` (Linux). |
| **Manter no topo / Sons** | Preferências de janela e feedback sonoro. |

### Arquivos de configuração

| Arquivo | Conteúdo |
| --- | --- |
| `config.json` | suas preferências (inclui a API Key) |
| `config.json.bak` | cópia da versão anterior, criada a cada salvamento |
| `model_stats.json` | latências medidas por modelo |
| `mystt_error.log` | erros de inicialização/execução |
| `.env` | opcional, alternativa para a API Key |

> Todos ficam fora do controle de versão (`.gitignore`).

---

## Modelos, preços e latência

![Tabela de modelos](docs/modelos.png)

- **Nada é fixo**: os campos aceitam qualquer ID. As listas são sugestões carregadas do catálogo da OpenRouter (**30 modelos de transcrição** e centenas de chat no momento em que isso foi escrito).
- **Teto de preço**: por padrão a lista mostra só LLMs até **US$ 0,15/M tokens de entrada** — 119 modelos hoje. Mude no ⚙ e a lista se ajusta na hora.
- **Latência medida**: a OpenRouter não publica latência confiável por modelo, então o botão **Medir latência** faz uma chamada de **1 token** por modelo (5 em paralelo), mede ida e volta e guarda em `model_stats.json`. Custa fração de centavo e respeita o filtro de busca (dá para medir só a família `claude`, por exemplo).
- A tabela ordena por nome, entrada, saída ou latência ao clicar nos títulos.

Sugestões que costumam funcionar bem em português:

| Modelo | Entrada/Saída (US$/M) |
| --- | --- |
| `openai/gpt-4o-mini` (padrão) | 0,15 / 0,60 |
| `anthropic/claude-haiku-5.5` | 0,10 / 0,50 |
| `deepseek/deepseek-v4.1-flash` | 0,05 / 0,20 |
| `qwen/qwen3.7-flash` | 0,03 / 0,13 |
| `~z-ai/glm-flash-latest` | 0,04 / 0,08 |

Para transcrição, `openai/whisper-large-v3-turbo` é o melhor custo-benefício; `openai/gpt-4o-mini-transcribe` e `google/gemini-3.5-transcribe` são alternativas.

---

## Estrutura do projeto

```
main.py                  entry point (instância única + tratamento de erro)
instalar.py              bootstrap do ambiente e registro do início automático
Instalar.bat             instalação com duplo clique
Desinstalar.bat          remove o início automático
instalar.sh              instalação no Linux
desinstalar.sh           remove o início automático e o atalho do menu no Linux
MyStt.vbs                lançador sem console
Iniciar_MyStt.bat        lançador com console (debug)
requirements.txt         dependências

mystt/
  app.py                 janela principal, estados, fluxo de gravação, clipboard, threads
  floating.py            botão flutuante (Canvas + transparentcolor) e toasts
  tray_icon.py           ícone da bandeja (pystray/Pillow), estados e menu
  hotkey.py              atalho global (RegisterHotKey no Windows, XGrabKey no Linux)
  recorder.py            captura de áudio (sounddevice, 16 kHz mono, WAV)
  openrouter.py          transcrição, revisão, catálogo de modelos e medição de latência
  winput.py              janela em foco, ativação e Ctrl+V (SendInput / X11)
  x11.py                 Linux: atalho global, foco, Ctrl+V e recorte de janela via Xlib
  autostart.py           início automático (winreg / .desktop)
  config.py              dataclass de configuração, validação, gravação atômica
  model_picker.py        tabela de modelos (preço + latência)
  model_stats.py         cache de latências
  winui.py               barra de título escura / esconder da barra de tarefas
  theme.py               paleta de cores

docs/                    imagens do README
config.json*             gerados em tempo de execução (não versionados)
```

---

## Arquitetura

O ponto central é que **só a thread do Tk toca na interface**.

- **UI (Tk)**: janela principal, botão flutuante e tray (via callbacks enfileirados).
- **Threads auxiliares**:
  - `AudioRecorder`: callback do PortAudio empilha buffers com `Lock`.
  - Transcrição/revisão: uma thread por gravação; resultados voltam por `queue.Queue` consumida por `_poll_ui()` no Tk.
  - Atalho global: thread própria com `GetMessageW`/`WM_HOTKEY` (Windows) ou `XGrabKey` (Linux); o evento entra em outra fila.
  - Tray: `pystray` roda em thread própria; cada item de menu apenas enfileira a ação.
- **Cópia atômica do config**: escreve `.tmp` e faz `replace`, guardando `.bak` da versão anterior.
- **Fallbacks**: atalho ocupado → tenta alternativas; revisão falhou → copia o texto bruto; janela de config fechada com chave vazia → nada é sobrescrito.

---

## Robustez

- **Instância única** (mutex nomeado no Windows, trava de arquivo no Linux): abrir de novo só mostra um aviso.
- **Config**: gravação atômica + `.bak` + validação de tipos; arquivo corrompido volta aos padrões em vez de derrubar o app.
- **Atalho**: se a combinação está em uso por outro programa, o app avisa e troca por uma livre.
- **Erros de API**: mensagens amigáveis para 401 (chave), 402 (créditos), 429 (limite), timeout.
- **Log**: `mystt_error.log` guarda stack traces; falhas na inicialização abrem um diálogo apontando para ele.

---

## Solução de problemas

| Sintoma | O que fazer |
| --- | --- |
| Nada acontece ao apertar o atalho | Confira se o app está rodando (ícone na bandeja) e qual atalho está ativo na linha de status do painel. |
| "Nenhum som detectado" | Verifique o microfone escolhido e se ele não está mudo/silenciado no sistema. |
| "API Key inválida" | Gere outra em <https://openrouter.ai/keys> e salve no ⚙. |
| "Sem créditos" | Adicione crédito na OpenRouter. |
| Ícone não aparece na bandeja | Clique na setinha **^** da bandeja e arraste o MyStt para a área visível (Windows 11 esconde ícones novos). No GNOME, ative a extensão AppIndicator. |
| Linux: o primeiro bipe soa mais baixo | A placa de som estava suspensa e ainda está acordando; os seguintes saem no volume normal. Se incomodar, aumente o silêncio inicial (`lead`) em `play_tone`, no `mystt/recorder.py`. |
| Uma alteração no código não teve efeito | O **✕** só esconde o painel. Use botão direito no microfone → **Sair** e abra o app de novo. |
| Linux: o app parou de iniciar sozinho | Se a pasta do projeto mudou de lugar, rode `./instalar.sh` de novo. |
| O app não abre | Veja `mystt_error.log` na pasta do projeto. |
| Atalho não registra | Outro app reservou a combinação; use ⚙ → **Capturar…**. |

---

## Limitações

- **Wayland**: o atalho global não funciona e a colagem automática não é confiável; use uma sessão X11. **macOS** não é suportado.
- Limites da OpenRouter: ~25 MB por upload, timeout de ~60 s de processamento por requisição; gravações muito longas podem precisar ser fatiadas.
- Alguns modelos não aceitam `language`/`temperature`; nesse caso o erro da API aparece na tela.
- O "colar automático" depende de o sistema permitir trocar a janela em foco; se bloquear, o texto continua no clipboard.

---

## Desenvolvimento

```bash
# ambiente (uv é opcional)
uv venv .venv
uv pip install -r requirements.txt

# rodar com console (para ver logs); no Linux: .venv/bin/python main.py
.venv\Scripts\python.exe main.py

# rodar sem tocar na sua configuração real
# no Linux: MYSTT_DATA_DIR=/tmp/mystt-dev .venv/bin/python main.py
$env:MYSTT_DATA_DIR = "$env:TEMP\mystt-dev"
.venv\Scripts\python.exe main.py
```

`MYSTT_DATA_DIR` move `config.json`, `config.json.bak`, `model_stats.json`, `mystt_error.log` e `.env` para outra pasta — útil para testes.

---

## Privacidade

- A **API Key** fica só no seu computador, em `config.json` (texto puro). Não há telemetria nem servidor intermediário.
- O **áudio** é enviado apenas para a OpenRouter (que o repassa ao provedor do modelo escolhido) no momento da transcrição.
- O **texto transcrito** é enviado ao provedor do LLM se a revisão estiver ligada; desligue a opção para não enviar nada além do áudio.
- Latências medidas ficam em `model_stats.json`, localmente.

---

## Licença

A definir. (Sem um arquivo `LICENSE`, o código fica sob direitos autorais reservados por padrão.)

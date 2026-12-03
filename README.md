# DubStudio

App de desktop (Windows), **100% gratuito**, para roteirizar e traduzir vídeos de YouTubers brasileiros encaixando no tempo, e para captar novos clientes.

## Fluxo de um vídeo

1. **Novo vídeo**: cole o **link do YouTube** (ou escolha o arquivo) e, se quiser, **cole o roteiro** corrigido (ou importe do Word). Marque os idiomas.
   - O app baixa o vídeo, transcreve no próprio PC (Whisper) e, se houver roteiro, **encaixa cada parágrafo dele no tempo da fala**.
   - Em seguida **adapta** o texto para cada idioma: gírias brasileiras viram gírias naturais do outro idioma, e cada parágrafo é escrito para durar o mesmo tempo do original (se ficar curto, complementa; se ficar longo, condensa).
2. **Tela do vídeo**: português à esquerda, o idioma da aba à direita (como um tradutor). Uma aba por idioma.
   - **Texto total**: o roteiro inteiro num campo grande, com o espelho traduzido ao lado. Ao mudar o português, o parágrafo alterado é readaptado sozinho.
   - **Parágrafos**: cada parágrafo com o tempo, ▶ para ouvir o original, barra de tempo 🟢🟡🔴, 📋 copiar, ↻ readaptar e a caixa **pronto** (traduzido e voz gerada no ElevenLabs). Parágrafos marcados como prontos não são readaptados sozinhos.
   - **Ritmo da voz** (caracteres por segundo), calibrado por criador e idioma, define o tamanho de cada fala.
3. **Exportar**: Premiere (XML com um marcador por parágrafo + SRT), legenda SRT, Word e texto.

No Premiere: **Arquivo → Importar** o `.xml`, importe também o `.srt` e arraste para a timeline. Depois é soltar cada áudio do ElevenLabs no início do marcador correspondente.

### Tradução (grátis)
Em Configurações → *Tradução adaptada*:
- **Gemini** (recomendado): chave grátis em aistudio.google.com/apikey. É o que adapta gírias e tempo.
- **Ollama**: modelo rodando no próprio PC, offline (ollama.com; ex.: `ollama pull qwen2.5:7b`).
- **Google Tradutor**: sem chave, mas literal. É o que o app usa se nada estiver configurado.
## Leads (grátis)

Busca até 10 canais brasileiros por dia (YouTube Data API, gratuita) e descarta:
- quem já tem faixa de áudio em outro idioma (checa os 4 últimos vídeos);
- canais de react, cortes, dark e afins (lista de palavras editável em Configurações).

Ordena por tamanho e por conteúdo de jogos, pega o e-mail da descrição e monta o e-mail a partir do modelo (`{canal}`, `{video}`, `{remetente}`). O envio é pelo Gmail dela, com o portfólio anexado.

### Configuração
- **YouTube Data API v3**: console.cloud.google.com → criar projeto → ativar "YouTube Data API v3" → *Credenciais → Criar chave de API*.
- **Gmail**: ative a verificação em 2 etapas e crie uma senha de app em myaccount.google.com/apppasswords.

As chaves ficam no Gerenciador de Credenciais do Windows. Os projetos e exportações ficam em `%APPDATA%\DubStudio\projetos`.

## Desenvolvimento

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\python main.py --debug
```

Precisa do FFmpeg no PATH (`winget install Gyan.FFmpeg`).

## Gerar o executável

```powershell
.\build.ps1
```

Gera `dist\DubStudio\`; copie a pasta inteira para o PC dela. **Rode a partir de um caminho curto** (ex.: `C:\dubstudio`), porque o limite de 260 caracteres do Windows quebra as DLLs da CUDA. Na GTX 1660 Ti, se faltar memória de vídeo, use `large-v3-turbo`.

## Atualizações

O app verifica sozinho se há versão nova (Configurações → **Atualizações**: *Verificar*, *Baixar e instalar*, *Reiniciar agora*). A atualização é pequena (só o código do app e das telas) e fica em `%APPDATA%\DubStudio\updates`. O instalador grande só precisa ser gerado de novo quando as bibliotecas mudam (`MIN_RUNTIME` em `app/version.py` e `RUNTIME` em `main.py`).

### Publicar uma versão (só o dono do repositório)

```powershell
.\release.ps1 1.0.1 "o que mudou"
```

O script atualiza `app/version.py`, faz o commit, cria a tag `v1.0.1` e envia. O GitHub Actions (`.github/workflows/release.yml`) só publica se a tag foi enviada pelo dono do repositório, está na `main` e bate com a versão do código. Contribuições de outras pessoas chegam como pull request e só entram se forem aceitas.

## Para depois
- Gerar os áudios direto pelo ElevenLabs (API com os créditos dela) e encaixar automaticamente.

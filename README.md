# DubStudio

App de desktop (Windows), **100% gratuito**, para roteirizar e traduzir vídeos de YouTubers brasileiros encaixando no tempo, e para captar novos clientes.

## ⬇️ Baixar

**[Baixar o Dubstudio para Windows (Dubstudio-Setup.exe)](https://github.com/gustabanez17/dubstudio/releases/latest/download/Dubstudio-Setup.exe)**

Abra o arquivo e siga o instalador (não precisa ser administrador). Depois, o próprio app avisa quando houver versão nova e se atualiza sozinho.

- Windows 10 ou 11, 64 bits. O download é grande (~1 GB) porque inclui a transcrição por placa de vídeo (NVIDIA); sem placa NVIDIA, ela roda no processador, mais devagar.
- Se o Windows mostrar "O Windows protegeu o computador", clique em **Mais informações → Executar assim mesmo** (o instalador não tem assinatura paga).
- Para desinstalar: *Configurações do Windows → Aplicativos → Dubstudio*. Seus vídeos e configurações ficam em `%APPDATA%\DubStudio`.

## Fluxo de um vídeo

1. **Novo vídeo**: cole o **link do YouTube** (ou escolha o arquivo) e, se quiser, **cole o roteiro** corrigido (ou importe do Word). Marque os idiomas.
   - O app baixa o vídeo, transcreve no próprio PC (Whisper) e, se houver roteiro, **encaixa cada parágrafo dele no tempo da fala**.
   - Em seguida **traduz** o texto para cada idioma, completo: tudo o que é dito, com as gírias trocadas pela expressão equivalente.
2. **Tela do vídeo**: português à esquerda, o idioma escolhido à direita (como um tradutor). Os idiomas ficam recolhidos na **seta ›** ao lado do idioma atual: clique nela para ver os outros, trocar de idioma ou adicionar um (+ Idioma).
   - **Texto total**: o roteiro inteiro num campo grande, com o espelho traduzido ao lado. Ao mudar o português, o parágrafo alterado é readaptado sozinho.
   - **Parágrafos**: cada parágrafo com o tempo, ▶ para ouvir o original, barra de tempo 🟢🟡🔴, 📋 copiar, ↻ readaptar e a caixa **pronto** (traduzido e voz gerada no ElevenLabs). Parágrafos marcados como prontos não são readaptados sozinhos.
   - **Ritmo da voz** (caracteres por segundo), calibrado por criador e idioma, define o tamanho de cada fala.
3. **🎬 Edição**: as falas do idioma escolhido (o último texto salvo), uma por linha, cada uma com o seu áudio do ElevenLabs.
   - **＋ Anexar áudio** em cada fala, **＋ Anexar vários…** (vários arquivos de uma vez, na ordem do nome, para as falas ainda sem áudio) ou **✂ Um áudio com tudo…** (um arquivo com todas as falas sem áudio, lidas em ordem: o app corta nas pausas entre elas; ouça ▶ para conferir).
   - Cada fala mostra se o áudio cabe no tempo, se a voz vai acelerar ou se o vídeo vai esticar ali. Os áudios ficam copiados na pasta do vídeo.
   - **Compilar** gera `<título>_<idioma>_dublado.mp4` na pasta do vídeo: o vídeo cortado no início de cada fala, cada voz no seu lugar e **nenhum som original** (nada em português). A voz que passa do tempo acelera até o limite escolhido (15% por padrão; mais que isso soa corrido) e o resto alonga aquele trecho do vídeo (câmera lenta até metade da velocidade, depois o último quadro parado). O silêncio no começo e no fim de cada áudio do ElevenLabs é cortado e o volume final é igualado.
   - **Acabamento** (fica salvo para os próximos vídeos):
     - **Legenda** gravada no vídeo, no ritmo da voz: *Limpa* (frase em branco com sombra), *Destaque* (2–3 palavras em maiúsculas, a palavra dita em amarelo) ou *Pop* (1–2 palavras coloridas que pulam ao entrar). A legenda segue o texto que a voz diz (o de quando o áudio foi anexado). Um `.srt` com o tempo do vídeo dublado é salvo junto sempre, pronto para subir no YouTube.
     - **Música de fundo**: uma trilha escolhida no PC (baixa, média ou alta), repetida até o fim, que abaixa 12 dB sozinha enquanto alguém fala e volta devagar depois.
     - **Pausas longas depois da fala**: quando a voz dublada termina bem antes da próxima fala, o pedaço parado do vídeo é cortado (fica um respiro de 0,35 s). Corta pausas acima de 3, 2 ou 1 segundo; o padrão é manter todas.
     - **Formato vertical 9:16** (Shorts, TikTok, Reels): o vídeo inteiro no meio e ele mesmo desfocado atrás, em 1080x1920, salvo como `…_dublado_vertical.mp4`.
     - Cada voz é levada ao mesmo nível antes da mistura e o som final fica no padrão do YouTube (-14 LUFS, pico até -1 dB), medido em duas passadas.
     - Depois de compilar, o app **confere o resultado**: imagem e som do mesmo tamanho, volume no padrão, sem estouro, duração para Shorts (até 3 min), falas sem áudio e áudios gerados antes da última mudança na tradução.
   - Ideias tiradas de projetos abertos: pyvideotrans (acelerar a voz e alongar o vídeo por trecho, medindo de novo cada trecho pronto), Auto-Synced-Translated-Dubs (cortar o silêncio das pontas), VideoLingo (igualar o volume da dublagem), ffmpeg-skill (música que abaixa sob a voz, volume em duas passadas, corte de pausas com respiro, vertical com fundo desfocado), claude-shorts (estilos de legenda e palavras por legenda) e ghost-editor (nivelar a voz antes de mixar e conferir o vídeo no fim).
4. **Exportar**: Premiere (XML com um marcador por parágrafo + SRT), legenda SRT, Word e texto.

No Premiere: **Arquivo → Importar** o `.xml`, importe também o `.srt` e arraste para a timeline. Depois é soltar cada áudio do ElevenLabs no início do marcador correspondente.

### Tradução
Em Configurações → *Tradução adaptada* (as mudanças são salvas sozinhas e valem na próxima tradução):
- **ChatGPT** (pago, por uso): chave em platform.openai.com → API keys. A API é cobrada à parte da assinatura ChatGPT Plus/Pro (precisa de crédito em *Billing*). Modelo padrão `gpt-6.2-sol`, editável.
- **Gemini** (grátis): a chave é obrigatória mesmo no plano grátis, em aistudio.google.com/apikey. Modelo padrão `gemini-3.8-flash`. Quando o Google desliga um modelo (o `gemini-2.5-flash` passou a responder 404 em dezembro de 2026), o app pergunta ao Google quais modelos a chave tem, troca sozinho para o melhor e salva; o campo *Modelo do Gemini* vazio também deixa o app escolher. O limite grátis do dia é de cada modelo: quando ele acaba no meio de uma tradução, o app segue com outro modelo da chave até o limite voltar (por volta das 5h de Brasília) e só para quando todos acabaram. O app pede ao Gemini o mínimo de raciocínio que cada modelo aceita, para responder mais rápido. Se uma resposta passa de 3 minutos, o app pede de novo e, se demorar outra vez, avisa que o Google está lento, não que a internet caiu.
- **Claude** (pago, por uso): chave em console.anthropic.com. Precisa do instalador novo (biblioteca `anthropic`); quem só recebeu a atualização automática vê um aviso pedindo para reinstalar.
- **Ollama**: modelo rodando no próprio PC, offline (ollama.com; ex.: `ollama pull qwen2.5:7b`).
- No automático, o app usa o primeiro com chave: ChatGPT, Gemini, Claude. Sem nenhuma chave, ele avisa o que configurar (o Google Tradutor foi removido: traduzia ao pé da letra e perdia as gírias).
- Os parágrafos vão em blocos de 12, vários ao mesmo tempo (*Blocos traduzidos ao mesmo tempo*, padrão 4): um vídeo de 10 minutos leva o tempo de poucos blocos, não de todos em sequência.

Se a tradução falhar (ex.: falta a chave), o lado traduzido mostra **❌ não traduziu** com **Tentar de novo**; depois de trocar o motor em Configurações, ele tenta de novo sozinho.

A tradução fica **salva no PC** (no banco de dados da conta) bloco a bloco, conforme cada um termina, e cada edição sua é salva em seguida (o que ainda estiver esperando é salvo ao minimizar ou fechar a janela). Ao abrir o app de novo, o vídeo aparece com a última versão sem chamar a API: só vão para a IA os parágrafos sem tradução ou cujo português mudou. O guia do vídeo também fica guardado. Um vídeo que estava sendo preparado quando o app fechou aparece como **⏸ Pausado**; **▶ Retomar** continua de onde parou.

### Diagnóstico
O botão **Diagnóstico** (na barra lateral, em todas as telas, e na tela de login) copia um texto para colar numa conversa com quem está ajudando: versão, motor e modelos em uso, quais chaves estão salvas (só *sim/não*, nunca a chave), a fila de preparo, os últimos erros do app com o detalhe técnico e os erros que a tela mostrou. Os erros ficam em `%APPDATA%\DubStudio\logs\erros.log`; chaves, tokens, e-mails e o nome do usuário do Windows são mascarados antes de gravar.

### Fila de preparo e Refazer
- Os vídeos são preparados **um de cada vez**, na ordem em que foram criados. Cada um mostra a posição na fila e os botões **⏸ Pausar**, **Cancelar** e **⤒ Passar na frente**. Um vídeo pausado fica com **▶ Retomar** (volta para o fim da fila). Ao pausar no meio, o download continua de onde parou; a transcrição recomeça; os parágrafos já traduzidos ficam.
- **↻ Refazer…** (na tela do vídeo) faz de novo com as configurações atuais: só a tradução, transcrição e tradução, ou reencaixar o seu português no tempo e traduzir. Apaga as traduções e as marcas de pronto daquele vídeo.

Como a adaptação funciona:
1. **Guia do vídeo**: antes de traduzir, o motor lê o roteiro inteiro e monta um guia (resumo, tom, termos e nomes que não se traduzem). Fica guardado e só é refeito quando o roteiro muda.
2. **Tradução com o roteiro todo à vista**: cada lote recebe o roteiro completo (o Ollama recebe uma janela em volta do lote), as frases já traduzidas e o guia.
3. **Tradução completa**: tudo o que é dito é traduzido, frase por frase, na mesma ordem, mesmo que fique um pouco literal ou passe do tempo. Nada é cortado, resumido ou acrescentado; gírias viram a expressão equivalente. Até a versão 1.0.7 o app encurtava frases para caber no tempo e perdia partes da fala: isso acabou.
4. **Tempo só como aviso**: o app mede o tempo falado (números e símbolos contam como falados, ex.: "2026" = "twenty twenty-six"). Frase que passa do limite fica inteira e ganha a nota "passa do tempo" (acelere a voz ou ajuste o corte).
5. **Checagem de estrutura**: frase que vier faltando é pedida de novo (até 3 vezes); nada some calado.
6. **Revisão cruzada** (*Revisão cruzada* em Configurações): outro motor confere se nada ficou de fora, o sentido e os termos. No automático, quem traduziu com Gemini é revisado pelo Claude e vice-versa, se as duas chaves estiverem salvas. Frase reprovada é refeita com o motivo e revisada de novo.

O que não ficou bom aparece como **⚠ para conferir** no parágrafo (com o motivo), e some quando ele é editado.
## Leads (grátis)

Busca até 10 canais brasileiros por dia (YouTube Data API, gratuita) e descarta:
- quem já tem faixa de áudio em outro idioma (checa os 4 últimos vídeos);
- canais de react, cortes, dark e afins (lista de palavras editável em Configurações).

Cada lead e cada youtuber aparece com a foto do canal ao lado do nome. A foto vem da própria página do canal (sem gastar cota). Se o youtuber não tiver link do canal salvo, ela vem do canal do vídeo mais recente dele.

Ordena por tamanho e por conteúdo de jogos, pega o e-mail da descrição e monta o e-mail a partir do modelo (`{canal}`, `{video}`, `{remetente}`). O envio é pelo Gmail dela, com o portfólio anexado.

Quando o canal não põe o e-mail na descrição mas tem um **e-mail comercial escondido** (o YouTube só mostra depois do "Não sou um robô"), o lead avisa com 🔒 e traz o botão **Abrir aba Sobre**. O app só detecta que o e-mail existe: quem revela é você, à mão, e cola em **Enviar e-mail**. A nota do lead aparece num círculo verde (60 ou mais) ou laranja (abaixo de 60).

### Configuração
Tudo fica no botão **⚙** ao lado de **Buscar leads agora**, em três passos (conectar contas, quais canais procurar e o e-mail que vai), com o passo a passo de cada chave e um botão **Testar chave**.
- **YouTube Data API v3**: console.cloud.google.com → criar projeto → ativar "YouTube Data API v3" → *Credenciais → Criar chave de API*.
- **Gmail**: ative a verificação em 2 etapas e crie uma senha de app em myaccount.google.com/apppasswords.

As chaves ficam no Gerenciador de Credenciais do Windows. Os projetos e exportações ficam em `%APPDATA%\DubStudio\projetos`.

## Desenvolvimento

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\python dubstudio.py --debug
```

Precisa do FFmpeg no PATH (`winget install Gyan.FFmpeg`).

**Tema:** escuro, claro ou igual ao Windows, pelo botão sol/lua da barra lateral ou em *Configurações → Aparência* (salvo por conta).

### Janela em Rust (Tauri)

A pasta `shell/` tem uma janela nativa em Rust ([Tauri 2](https://tauri.app)) que pode substituir o pywebview. O trabalho pesado continua em Python, que vira um "motor" sem janela:

- a janela em Rust inicia `dubstudio.py --backend` escondido;
- o motor serve a interface (`ui/`) e a API em `127.0.0.1`, protegidas por um código que só a janela recebe (`app/server.py`);
- `ui/bridge.js` recria o `window.pywebview.api` por cima disso, então o `app.js` é o mesmo nas duas janelas;
- seleção de arquivos e reinício passam do motor para a janela pelo stdin/stdout;
- ao fechar a janela, o motor fecha junto. O log do motor fica em `%APPDATA%\DubStudio\logs\motor.log`.

Para rodar a partir do código, precisa de Rust e das ferramentas de C++ do Visual Studio:

```powershell
winget install Rustlang.Rustup
winget install Microsoft.VisualStudio.2022.BuildTools --override "--quiet --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended"
$env:DUBSTUDIO_PYTHON = "$PWD\.venv\Scripts\python.exe"
cd shell; cargo run -- --no-update
```

`.\build.ps1 -Tauri` gera `dist\dubstudio\dubstudio.exe` (a janela em Rust), com o motor em `dist\dubstudio\backend\`. O `.\build.ps1` sem `-Tauri` continua gerando o app com pywebview.

### Testes

```powershell
.\.venv\Scripts\pip install -r requirements-test.txt
.\.venv\Scripts\python -m pytest -q
```

Os testes ficam em `tests/` e não precisam de internet, chaves nem placa de vídeo: cobrem o encaixe do roteiro no tempo, a adaptação (com a IA simulada), as exportações (SRT, Word, Premiere), o banco de dados, os filtros de leads e o atualizador (inclusive pacotes corrompidos ou maliciosos). O GitHub Actions (`.github/workflows/tests.yml`) roda os testes no Windows a cada push e pull request, e o `release.ps1` e o `release.yml` só publicam uma versão se eles passarem.

## Gerar o executável

```powershell
.\build.ps1
```

Gera `dist\dubstudio\` (com o `dubstudio.exe`). **Rode a partir de um caminho curto** (ex.: `C:\dubstudio`), porque o limite de 260 caracteres do Windows quebra as DLLs da CUDA. Na GTX 1660 Ti, se faltar memória de vídeo, use `large-v3-turbo`.

### Instalador para download

```powershell
.\build.ps1 -Installer
gh release upload v1.0.2 dist\Dubstudio-Setup.exe --clobber
```

Gera `dist\Dubstudio-Setup.exe` (precisa do [Inno Setup 6](https://jrsoftware.org/isinfo.php): `winget install JRSoftware.InnoSetup`) e anexa à última versão publicada, que é para onde o link **Baixar** aponta. Cada versão nova publicada pelo `release.ps1` leva o instalador da anterior junto, então o link nunca quebra. O instalador instala por usuário em `%LOCALAPPDATA%\Programs\Dubstudio`, cria os atalhos e aparece em *Aplicativos* para desinstalar. Ele só precisa ser gerado de novo quando as bibliotecas mudarem (`MIN_RUNTIME`); quem instalar uma versão antiga recebe o resto pelo pop-up de atualização.

## Login (Google, Discord ou e-mail)

Cada pessoa entra com a própria conta e tem os próprios vídeos, criadores, leads, configurações e chaves (`%APPDATA%\DubStudio\perfis\<conta>`). Não existe cadastro dentro do app: quem valida é o Google, o Discord ou o e-mail. A primeira conta que entrar fica com os dados criados antes do login existir.

O login passa pelo **Supabase Auth** (plano grátis), que conversa com os três provedores. Configuração, uma vez só:

1. Crie um projeto em [supabase.com](https://supabase.com) (grátis).
2. **Authentication → URL Configuration → Redirect URLs**: adicione `http://localhost:53682/callback`.
3. **Google**: no [Google Cloud Console](https://console.cloud.google.com/apis/credentials), *Criar credenciais → ID do cliente OAuth → Aplicativo da Web*, com o URI de redirecionamento `https://<seu-projeto>.supabase.co/auth/v1/callback`. Cole o ID e a chave secreta em **Authentication → Providers → Google** no Supabase.
4. **Discord**: em [discord.com/developers](https://discord.com/developers/applications), *New Application → OAuth2*, adicione o redirect `https://<seu-projeto>.supabase.co/auth/v1/callback` e cole o Client ID e o Client Secret em **Providers → Discord**.
5. **E-mail**: já vem ativo. Para o e-mail também trazer um código (além do link), edite **Authentication → Emails → Magic Link** e inclua `{{ .Token }}`. O plano grátis envia poucos e-mails por hora; para mais, configure um SMTP próprio em **Authentication → Emails → SMTP**.
6. Em `app/auth_config.py`, preencha `SUPABASE_URL` e `SUPABASE_ANON_KEY` (Project Settings → API; essa chave é pública) e publique uma versão.

Enquanto `auth_config.py` estiver vazio, o app abre sem login (todos no PC veem os mesmos dados).

## Atualizações

O app verifica sozinho se há versão nova (Configurações → **Atualizações**: *Verificar*, *Baixar e instalar*, *Reiniciar agora*). A atualização é pequena (só o código do app e das telas) e fica em `%APPDATA%\DubStudio\updates`. O instalador grande só precisa ser gerado de novo quando as bibliotecas mudam (`MIN_RUNTIME` em `app/version.py` e `RUNTIME` em `dubstudio.py`).

### Publicar uma versão (só o dono do repositório)

```powershell
.\release.ps1 1.0.1 "o que mudou"
```

O script atualiza `app/version.py`, faz o commit, cria a tag `v1.0.1` e envia. O GitHub Actions (`.github/workflows/release.yml`) só publica se a tag foi enviada pelo dono do repositório, está na `main` e bate com a versão do código. Contribuições de outras pessoas chegam como pull request e só entram se forem aceitas.

## Para depois
- Gerar os áudios direto pelo ElevenLabs (API com os créditos dela) e encaixar automaticamente.

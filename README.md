# Emissor TN independente

Aplicativo Windows x64 para consultar pedidos no Tri7, emitir certidões pelo Chrome e incluir os PDFs no GED. Este pacote contém o código da versão **0.2.179**, o motor Python **0.2.179** e a extensão Chrome **0.1.69**.

## Retomar no Codex em outro computador

1. Extraia todo o ZIP em uma pasta própria. Abra no Codex a pasta interna **Emissor-TN-Independente**, onde estão este README, `package.json` e `src-tauri`.
2. Para retomar o contexto no primeiro chat, use o texto abaixo.
3. Para gerar seu primeiro executável local, siga **Compilar no Windows**. Configure a extensão e o Tri7 nessa máquina quando for usar a emissão real.

> Este é o Emissor TN independente 0.2.179. Leia o README e use esta pasta como base. Preserve os fluxos de emissão e GED e teste mudanças com os dados simulados do projeto.

O ZIP segue o formato da entrega original. Ele contém fontes, recursos, testes e scripts de build. O executável Windows e o pacote assinado para publicação são entregas separadas. Preferências, senhas do Tri7, arquivos de credenciais, PDFs de pedidos, diário do GED, dependências instaladas, histórico Git e chave privada de atualização ficam fora do ZIP.

## Como o aplicativo funciona

### Emitir certidões

Na tela inicial, escolha **Emitir certidões**. O fluxo tem cinco etapas.

1. **Pedido** consulta o Tri7 pelo número do pedido e permite escolher a pasta-base dos PDFs. A primeira configuração usa a Área de Trabalho do Windows, inclusive quando ela está redirecionada.
2. **Pessoas e imóveis** apresenta os outorgantes e as matrículas para revisão. Os dados de pessoas físicas e jurídicas seguem regras próprias em cada portal.
3. **Certidões** mostra as opções compatíveis com os titulares e os imóveis. A lista cobre Receita Federal, TST, SEFAZ-GO, TJGO de primeiro e segundo graus, débitos de imóvel e de contribuinte de Morrinhos, TRF1, ITR e CCIR. As certidões que dependem de um imóvel ficam indisponíveis se os dados necessários estiverem ausentes.
4. **Revisão** mostra seleção, destino e situação da conexão com a extensão antes de iniciar.
5. **Execução** mostra o progresso por certidão e titular. A extensão abre os portais, preenche os campos, aciona as etapas automatizadas e identifica os downloads. A interface permite abrir o portal ou PDF, avançar para a próxima certidão, salvar a página de erro em PDF e cancelar a emissão.

O destino segue o formato `<pasta-base>/Pedido <número formatado>/Certidões`. A pasta escolhida é lembrada para as próximas emissões. Os botões de navegação ficam no rodapé e o conteúdo das etapas rola acima deles. A casinha na barra lateral volta ao início tanto na emissão quanto no GED.

### Incluir no GED

Na tela inicial, escolha **Incluir no GED**, informe o pedido e selecione a pasta correspondente. O motor inspeciona os PDFs, prepara os documentos por outorgante e apresenta os avisos para revisão. Após a confirmação, envia os PDFs e consulta a aprovação pela API Tri7. Essa etapa pode gravar documentos no pedido real.

O motor registra a operação em um diário local. Se o aplicativo for fechado durante uma inclusão ou o retorno da API for incerto, confira o estado do pedido e use a reconciliação antes de repetir a operação. Os testes do repositório usam documentos e respostas simuladas.

## Configurar em uma estação nova

### Extensão Chrome

1. No Emissor, abra o menu da extensão e clique em **Configurar extensão**. O aplicativo copia os arquivos para `%LOCALAPPDATA%\br.cartorio.emissortn\extension` e abre `chrome://extensions`.
2. Na primeira configuração, habilite o **Modo do desenvolvedor** e use **Carregar sem compactação** com a pasta indicada pelo Emissor, no perfil do Chrome usado para emitir. Depois de atualizar o Emissor, execute **Configurar extensão** novamente e use **Recarregar** no cartão da extensão.
3. Volte ao Emissor e confira o indicador **Extensão conectada**. A ponte usa `127.0.0.1:43871`. Se aparecer **Extensão em uso por outra sessão**, feche a outra instância do Emissor que estiver usando a extensão e tente novamente. O Emissor do HUB também utiliza essa porta.

O executável descompacta o motor em uma pasta temporária de execução. Para manter o cadastro no Chrome funcionando depois de fechar ou atualizar o aplicativo, carregue a extensão a partir da pasta permanente indicada acima.

### API Tri7

- Em **Credenciais Tri7**, informe o **Servidor da API Tri7**, o **Usuário da API** e a **Senha da API**. O campo de servidor recebe a URL HTTPS fornecida pelo cartório. Em uma instalação nova, o Emissor sugere o servidor usado pelo projeto e aguarda a configuração das credenciais.
- Outro cartório que use uma API Tri7 compatível pode informar seu próprio servidor e suas credenciais. A estação precisa alcançar o servidor e a conta precisa de permissão para as consultas e, quando aplicável, para o GED. Os portais estaduais e municipais seguem as integrações implementadas no código.
- A tela de configuração abre diretamente. A senha pedida em **Importar credenciais** corresponde ao arquivo `.tri7cred`. A senha da própria API é gravada com a proteção do Windows. Em outro computador, configure as credenciais pela interface.

| Dados de execução | Local no Windows |
| --- | --- |
| Pasta permanente da extensão | `%LOCALAPPDATA%\br.cartorio.emissortn\extension` |
| Diário de operações do aplicativo independente | `%LOCALAPPDATA%\br.cartorio.emissortn\operation.json` |
| Configuração da pasta-base e conexão Tri7 | `%USERPROFILE%\.emissor-certidoes\settings.json` e `property-api-connection.json` |
| Diagnóstico da emissão | `%USERPROFILE%\.emissor-certidoes\logs\emissor-certidoes.log` |
| Registros do atualizador | `%LOCALAPPDATA%\br.cartorio.emissortn\updates\transaction-*` |

## Mapa do código

| Local | Responsabilidade |
| --- | --- |
| `src/features/emissor/` | Telas React e TypeScript, formulários, estado das etapas, progresso, credenciais e ações do GED. |
| `src/features/updates/` | Aviso de nova versão, verificação manual, comandos e estados do atualizador. |
| `src-tauri/src/engine/` e `src-tauri/src/payload.rs` | Inicialização do motor embarcado, transporte JSON por linhas via entrada e saída do processo e diagnóstico do runtime. |
| `src-tauri/src/updater/` | Consulta ao GitHub Releases, validação do manifesto e do binário, troca do executável e recuperação. |
| `automations/emissor-engine/src/certidoes_app/hub_engine.py` | Entrada do motor Python, contratos com a interface, operações e eventos. |
| `automations/emissor-engine/src/certidoes_app/` | Regras de pessoas, imóveis e certidões, clientes Tri7, preparação de PDFs, GED, armazenamento e diagnóstico. |
| `automations/emissor-engine/src/certidoes_app/extension/` | Servidor local, protocolo da extensão e coordenação dos itens de emissão e downloads. |
| `automations/emissor-engine/extension/` | Extensão Manifest V3. `background.js` é o service worker. `content/` contém os scripts por portal. |
| `automations/emissor-engine/tests/` e `src/**/*.test.*` | Testes do motor, dos contratos, da extensão e das telas. As páginas simuladas estão em `tests/fixtures/portals/` do motor. |
| `scripts/` | Build do motor via PyInstaller, empacotamento do executável e preparação do manifesto assinado para o GitHub. |

## Estado desta versão

- **0.2.177** consolidou a instalação da extensão em uma pasta permanente e os ajustes de configuração e navegação. A escolha de pasta-base e o servidor Tri7 configurável também estão incorporados.
- **0.2.178** adicionou o clique automático em **Emitir** para Federal e Estadual. Em uma estação real, os registros mostraram preenchimento correto, seguido de espera por clique manual nos dois portais.
- **0.2.179** corrige as duas diferenças encontradas nos formulários públicos. Na SEFAZ-GO, a confirmação fica na aba que o Emissor acompanha durante o envio automático. Na Receita Federal, o Emissor aciona o botão do portal mesmo quando o hCaptcha invisível já está carregado. A verificação visível e a escolha sobre certidão existente ficam com o usuário.
- **Validação da 0.2.179** incluiu 62 testes direcionados, o build Windows e a conferência da extensão embarcada, do SHA-256 e da assinatura do manifesto de atualização. Os cenários de submissão usaram formulários simulados com as características observadas nos portais. A emissão de ponta a ponta dessa versão com um pedido real permanece pendente.
- Os relatórios antigos em `docs/` registram resultados de versões anteriores. Para diagnosticar uma mudança nova, reproduza o caso com um teste focado e consulte o log da extensão na estação.

## Compilar no Windows

Use Python **3.11 ou superior de 64 bits**, **Node.js 24 LTS a partir de 24.15**, npm, Rust com alvo Windows MSVC x64 e o Visual Studio Build Tools com as ferramentas C++ e um Windows SDK. As telas empacotadas usam o **Microsoft Edge WebView2 Runtime**. Se o compilador C++ estiver fora do PATH, abra o **Developer PowerShell** x64 do Visual Studio e navegue até a pasta do projeto.

Na raiz extraída, execute no PowerShell.

```powershell
py -3 -m venv .venv
$python = (Resolve-Path .\.venv\Scripts\python.exe).Path
& $python -m pip install -e ".\automations\emissor-engine[build]"
.\scripts\Compilar.ps1 -Python $python
```

Caso a instalação do Python exponha só `python`, use `python -m venv .venv` no primeiro comando. O executável sai em `build/Emissor-TN-0.2.179-Independente.exe`. O próprio script valida o motor com `--check-runtime`. Na primeira compilação, deixe o npm e o Cargo baixarem as dependências. Use `-Offline` em compilações posteriores se os caches locais já estiverem preenchidos.

### Testar sem acessar o cartório

```powershell
npm ci
npm test
npm run build

$python = (Resolve-Path .\.venv\Scripts\python.exe).Path
& $python -m playwright install chromium --only-shell
Push-Location .\automations\emissor-engine
try {
    & $python -m pytest tests/extension -q
    & $python -m pytest tests/test_hub_engine.py -k "runtime_check_requires or explicit_offline_fixture" -q
} finally {
    Pop-Location
}
```

`npm run dev` inicia o Vite para trabalho de interface. Os comandos nativos do Emissor dependem do Tauri e do motor. Para conferir o fluxo integrado, rode o executável gerado e use uma estação, API e pedido apropriados ao teste.

## Atualizações e publicação

O Emissor consulta a release estável [deste repositório](https://github.com/oGusta-Campos/Emissor-Certidoes-Fiscais/releases) ao iniciar. O ícone de setas circulares também faz a consulta. O manifesto é verificado com a chave pública Ed25519 incorporada. O aplicativo verifica tamanho, SHA-256 e runtime do executável antes da substituição. A instalação acontece mediante confirmação do usuário e preserva o executável anterior para recuperação.

As releases do canal original [EmissorTN](https://github.com/ticartoriomorrinhos-dotcom/EmissorTN/releases) são copiadas para cá a cada hora pelo workflow [Espelhar releases do EmissorTN](.github/workflows/espelhar-releases.yml), que também pode ser executado manualmente na aba Actions. Os arquivos são copiados sem alteração, então a assinatura original continua válida. Instalações com versões anteriores a esta mudança continuam consultando o EmissorTN até instalarem uma versão que já aponte para este repositório.

Para uma nova versão distribuída, sincronize os números do app e do motor descritos em [Atualizações do Emissor TN](docs/ATUALIZACOES-GITHUB.md). Se a extensão mudar, atualize sua versão em `automations/emissor-engine/extension/manifest.json` e a expectativa do teste correspondente. Rode os testes, escreva as notas em UTF-8 e use `scripts/PrepararRelease.ps1` na estação autorizada a assinar. Publique como uma release estável com tag `v<versão>` e os quatro arquivos gerados, o executável, `latest.json`, `latest.json.sig` e `update-public-key.hex`.

**No computador de casa**, use `Compilar.ps1` para desenvolver e gerar executáveis de teste. A chave pública acompanha o código, e a chave privada original fica protegida pelo Windows na estação que assina as releases. Para continuar entregando atualizações às instalações atuais, gere o pacote assinado na estação que já possui essa chave. A assinatura do manifesto de atualização é distinta da assinatura Authenticode de um executável Windows.

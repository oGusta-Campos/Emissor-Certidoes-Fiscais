# Atualizações do Emissor TN

Canal consultado pelo aplicativo: https://github.com/oGusta-Campos/Emissor-Certidoes-Fiscais/releases

Origem espelhada: https://github.com/ticartoriomorrinhos-dotcom/EmissorTN/releases

## Espelhamento

O workflow `.github/workflows/espelhar-releases.yml` roda a cada hora (e pela aba
Actions, em **Run workflow**) e executa `scripts/espelhar-releases.sh`. Para cada
release publicada na origem que ainda não existe aqui, ele cria a release como
rascunho com a mesma tag, título e notas, envia todos os arquivos (executável,
`latest.json`, `latest.json.sig`, `update-public-key.hex`) e só então a publica.
Releases já existentes não são recriadas nem sobrescritas; arquivos que faltarem
são completados. No fim, a release que é a mais recente na origem é marcada como
**latest** aqui, que é o endereço `releases/latest/download/latest.json` usado
pelo aplicativo. Agendamentos do GitHub Actions só rodam a partir da branch padrão.

O manifesto assinado das releases espelhadas continua apontando o executável no
repositório original. O aplicativo aceita no campo `url` assinado tanto esse
endereço quanto o deste repositório, mas sempre baixa o executável daqui, com o
mesmo nome e tag. A segurança não depende do endereço: o arquivo baixado precisa
ter o SHA-256 e o tamanho que estão no manifesto assinado, senão é descartado.

Instalações com versões anteriores a esta mudança continuam consultando o
repositório original até instalarem uma versão que já aponte para cá.

O aplicativo consulta a publicação estável ao iniciar. A casinha continua sendo
a única ação de início; o novo ícone de setas circulares na lateral permite
consultar atualizações manualmente. A consulta automática sem internet é silenciosa.

Uma nova versão gera um aviso com notas, **Atualizar e reiniciar** e **Agora não**.
A atualização não interrompe solicitações, emissões ou operações do GED. O motor
é encerrado apenas quando está ocioso. O executável é trocado por uma cópia auxiliar,
depois que o processo original termina. A versão anterior fica preservada ao lado
do executável, com nome `EmissorTN-anterior-<identificador>.exe`.

## Preparar uma versão

1. Atualizar a versão de `package.json`, `package-lock.json`, `src-tauri/Cargo.toml`,
   `src-tauri/Cargo.lock`, `src-tauri/tauri.conf.json`, `engine-host.json`,
   `pyproject.toml` e `certidoes_app/version.py`. Usar três números, como `0.2.175`.
2. Executar os testes apropriados e corrigir falhas novas.
3. Escrever as notas da versão em um arquivo UTF-8.
4. Na raiz do projeto, executar:

```powershell
.\scripts\PrepararRelease.ps1 -NotesFile .\notas-da-versao.txt
```

5. Criar uma release **estável** com tag `v<versão>` e enviar somente os quatro
   arquivos de `build/releases/v<versão>/`: executável, `latest.json`,
   `latest.json.sig` e `update-public-key.hex`.
6. Publicar a release após todos os uploads terminarem. Nunca substituir os
   arquivos de uma versão já distribuída; incrementar o número em cada atualização.

O repositório de distribuição não precisa receber o código-fonte deste projeto.

## Assinatura e recuperação

O manifesto é verificado com Ed25519 antes de confiar em versão, URL, tamanho ou
hash. O download deve corresponder ao SHA256 e tamanho assinados; também passa
pelo diagnóstico interno antes de qualquer substituição.

A chave privada fica protegida por DPAPI em
`%LOCALAPPDATA%/EmissorTN-build-tools/signing/update-key.dpapi`, fora do projeto.
Ela depende deste usuário do Windows. Não enviar esse arquivo ao GitHub. A chave
pública é `src-tauri/update-public-key.hex`; o preparo de release confere que ela
corresponde à chave privada, evitando trocar a identidade de assinatura por acidente.

Registros ficam em `%LOCALAPPDATA%/br.cartorio.emissortn/updates/transaction-*`.
Falhas na instalação mantêm ou restauram o executável anterior. Falhas após o
fechamento reabrem a versão anterior quando possível e apresentam uma mensagem.

Limitações pequenas conhecidas desta primeira entrega: os arquivos temporários
das transações concluídas são mantidos para diagnóstico; fechar o aviso durante
uma consulta manual pendente pode fazer o aviso reaparecer quando ela termina.
Nenhum desses casos instala uma versão sem ação do usuário.

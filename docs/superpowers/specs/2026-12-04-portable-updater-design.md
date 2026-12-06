# Atualização portátil do Emissor TN

Implementa o fluxo proposto na conversa e solicitado para o repositório público
https://github.com/ticartoriomorrinhos-dotcom/EmissorTN.

- Preservar o executável único, configurações locais, emissão e GED.
- Consultar GitHub Releases ao abrir, sem bloquear o aplicativo e sem exigir token.
- Mostrar a versão disponível e permitir adiar; oferecer consulta manual na lateral.
- Instalar somente após ação do usuário e quando não houver solicitação ou operação em andamento.
- Baixar um manifesto JSON e assinatura Ed25519; verificar assinatura antes de confiar
  em versão, tamanho, SHA256 e URL. Aceitar somente HTTPS e releases deste repositório.
- Ausência de release ou de internet não impede o uso. Erros de consulta automática
  não abrem janelas; a consulta manual permite informar o resultado.
- O próprio executável inclui o modo auxiliar de atualização. Uma cópia temporária
  aguarda a saída do processo original, verifica os arquivos novamente e substitui
  o executável no mesmo local. Não executar PowerShell para substituir arquivos.
- Conferir que o processo aguardado é o dono do caminho de destino. Não encerrar
  outros processos e não atualizar um arquivo arbitrário indicado pelo chamador.
- Guardar a versão anterior e restaurá-la se a troca ou reinicialização falhar.
- Assinar as versões com chave privada protegida por DPAPI fora do repositório.
- Publicar somente binário, manifesto, assinatura, notas e chave pública; não publicar
  fontes, configurações, credenciais ou chave privada.

Alternativas: o plugin oficial Tauri requer distribuir instaladores NSIS/MSI;
um simples download manual não atualiza o executável no lugar. Foi mantida a
alternativa portátil indicada anteriormente, com confirmação antes da instalação.

Decisões de implementação: Rust no transporte/validação e auxiliar; React no aviso;
Python somente na ferramenta local de assinatura/publicação, já disponível no build.
Um manifesto e assinatura em assets `latest.json` e `latest.json.sig` permitem
consulta pública por URL estável, sem limites compartilhados da API REST.

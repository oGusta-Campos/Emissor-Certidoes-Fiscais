# Entrega 0.2.174 — 04/12/2026

Executável: `%USERPROFILE%/Desktop/EmissorTN.exe`.
Release pública: https://github.com/ticartoriomorrinhos-dotcom/EmissorTN/releases/tag/v0.2.174

SHA256: `5C8FA59DCFF3D7DE95FE4DE7FD763B2DAA388DB1B231DCB1257EF7187F80FAD4`.

## Validação

- Build de produção e diagnóstico do motor .174 concluídos.
- Interface: 48 testes aprovados; TypeScript e build aprovados.
- Rust: 26 testes aprovados, incluindo assinatura, integridade, bloqueio durante operações e recuperação.
- Atualização real de uma cópia .173 para .174: consulta ao GitHub, download, troca no mesmo caminho, backup e reinício aprovados. Interface reabriu em .174 com extensão e API conectadas. Marcadores started/completed presentes e hash do arquivo idêntico ao publicado.
- Diagnóstico do executável entregue: versão .174, protocolo 1, sem Qt; consulta pública sem nova versão, como esperado.
- Suíte Python: 464 aprovados e 16 falhas já presentes na linha de base; 12 divergências de contratos anteriores e 4 por dependências opcionais Pillow/pywin32 ausentes. Não são falhas introduzidas pelo atualizador.

## Revisão e limites

Revisão independente identificou uma falha de recuperação após o encerramento: corrigida e coberta por regressão RED/GREEN. Duas melhorias pequenas ficaram registradas: descarte dos arquivos temporários de transações concluídas e impedir reaparecimento do aviso dispensado durante consulta manual pendente. Nenhuma instala atualização sem ação do usuário.

O atualizador confere assinatura própria e SHA256. A assinatura do manifesto não equivale a um certificado Authenticode do Windows. As configurações e documentos permanecem nos locais existentes.

Instruções para próximas publicações: `docs/ATUALIZACOES-GITHUB.md`. A chave privada DPAPI fica somente neste usuário do Windows, fora do projeto e fora do GitHub.

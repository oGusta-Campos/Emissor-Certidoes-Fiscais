# Portable Updater Implementation Plan

> **For agentic workers:** Use superpowers:executing-plans in this session;
> record progress and validate each task before the next.

**Goal:** entregar um novo executável portátil com atualização assinada via GitHub Releases.
**Architecture:** manifesto assinado, transporte HTTPS restrito ao GitHub, auxiliar
embutido no mesmo executável, troca transacional após saída segura do motor.
**Tech Stack:** Rust/Tauri, reqwest, ed25519-dalek, sha2, semver, React/TypeScript, Python.
**Spec:** ../specs/2026-12-04-portable-updater-design.md

## Global Constraints

Repositório público de distribuição: ticartoriomorrinhos-dotcom/EmissorTN.
Não interromper emissão/GED. Não publicar fontes ou segredos. Nunca confiar em
manifesto sem assinatura nem executar binário com tamanho/hash divergente.

## Review Focus

- Concorrência entre consulta do motor, início de operação e instalação.
- Troca parcial do arquivo, pasta sem permissão e restauração da versão anterior.
- URLs/redirects não autorizados, respostas grandes e arquivo truncado.
- Versões iguais/antigas/pré-lançamento e assinatura de origem diferente.
- Auxiliar acionado com PID/caminho incorreto ou processo original que não termina.

## Task 1: Contrato assinado e transporte

Files: src-tauri/src/updater/{mod.rs,manifest.rs,network.rs}; Cargo.toml;
scripts/release_signing.py; src-tauri/update-public-key.hex.
- [x] Escrever testes de assinatura, versão, host, tamanho/hash e limites.
- [x] Observar falhas; implementar verificação e transporte; executar testes.
- [x] Gerar chave DPAPI local e validar interoperabilidade Python/Rust.

## Task 2: Auxiliar e encerramento seguro

Files: updater/{worker.rs,transaction.rs}; engine/mod.rs; main.rs.
- [x] Testes de troca/rollback e política de instalação sem interromper trabalhos.
- [x] Implementar auxiliar com PID/caminho conferidos, handshake e backup.
- [x] Integrar comandos Tauri e modo auxiliar anterior ao single-instance.

## Task 3: Interface

Files: src/features/updates/*; main.tsx; emissor-workspace.tsx; shell/icons.tsx.
- [x] Testar consulta inicial, indisponibilidade de rede, adiar e bloqueio ocupado.
- [x] Implementar aviso, botão de consulta e instalação apenas por ação do usuário.
- [x] Executar npm test e validação de tipos.

## Task 4: Compilar, revisar e distribuir

Files: scripts/Compilar.ps1, build_emissor_engine.ps1, publicação e documentação.
- [x] Empacotar e testar executável anterior de verificação com atualizador.
- [x] Incrementar versão para 0.2.174, conferir descritores e recompilar.
- [x] Revisão independente do diff e correção de achados importantes.
- [x] Assinar e publicar release com binário e metadados no repositório indicado.
- [x] Validar consulta pública e troca real em cópia temporária do aplicativo.
- [x] Entregar executável novo na Área de Trabalho, preservando os anteriores.

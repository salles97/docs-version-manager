# Task 5 — Condomínios, pacotes e documentos

## Status

Correções aprovadas implementadas sobre a base `2c43b78`.

## Correções

- `Document.git_path` deixou de ser globalmente único. A migração `0002`
  materializa `condominium_id` em documentos, remove a constraint antiga e
  cria `uq_documents_condominium_git_path`.
- A busca preventiva de documentos usa o condomínio do pacote. Caminhos iguais
  em condomínios diferentes são aceitos; colisões no mesmo condomínio retornam
  409.
- `POST /condominios/{id}/pacotes` reutiliza `validate_code()` de
  `documents/naming.py` e rejeita código inseguro com 422 antes de persistir.
- A criação de condomínio persiste `PENDING` antes da chamada externa. Sucesso
  grava owner/repositório, muda para `ACTIVE` e concede acesso ao admin.
- Rejeições confirmadas do GitHub mudam o registro para `FAILED` com motivo.
  Resultado incerto preserva `PENDING`. Conflito de persistência após a criação
  remota retorna 409 e deixa o condomínio em `FAILED`.
- Commits sujeitos a unicidade tratam `IntegrityError` com rollback e resposta
  409.

## TDD — RED/GREEN

- RED: 4 falhas esperadas provaram ausência de persistência `PENDING/FAILED`,
  validação de pacote e escopo de `git_path`.
- GREEN: cenários de caminhos entre/no mesmo condomínio, código inválido,
  falha confirmada/incerta e conflito após criação remota foram aprovados.

## Testes e qualidade

- Testes focados: 21 aprovados.
- Suíte completa: 61 aprovados.
- Ruff: aprovado.
- mypy estrito: aprovado em 27 arquivos.
- Migração `0001 -> 0002` aplicada com sucesso no PostgreSQL de integração.

## Preocupações

- Um conflito local após o GitHub criar o repositório deixa o condomínio
  `FAILED`, mas o repositório remoto pode ficar órfão porque o gateway ainda não
  oferece operação compensatória de exclusão.
- Registros `PENDING` causados por resultado incerto exigirão reconciliação
  posterior.
- Permanecem os avisos preexistentes da chave HMAC de desenvolvimento com menos
  de 32 bytes.

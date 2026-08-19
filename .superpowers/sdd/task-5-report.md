# Task 5 — Condomínios, pacotes e documentos

## Status

Correções aprovadas implementadas sobre a base `99bcb11`.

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
- O slug de `github_repository` agora é reservado no primeiro commit
  `PENDING`, antes da chamada ao GitHub. A mesma reserva permanece em
  `PENDING`, `FAILED` e `ACTIVE`, portanto nomes equivalentes retornam 409 sem
  uma segunda chamada externa.
- Commits sujeitos a unicidade tratam `IntegrityError` com rollback e resposta
  409.

## TDD — RED/GREEN

- RED: 4 falhas esperadas provaram ausência de persistência `PENDING/FAILED`,
  validação de pacote e escopo de `git_path`.
- GREEN: cenários de caminhos entre/no mesmo condomínio, código inválido,
  falha confirmada/incerta e conflito após criação remota foram aprovados.
- RED adicional: nome equivalente a um condomínio `PENDING` retornava 503 e
  efetuava uma segunda chamada ao GitHub.
- GREEN adicional: o registro `PENDING` contém o slug reservado e a tentativa
  equivalente retorna 409 com apenas uma chamada externa.

## Testes e qualidade

- Testes focados: 22 aprovados.
- Suíte completa: 62 aprovados.
- Ruff: aprovado.
- mypy estrito: aprovado em 27 arquivos.
- Migração `0001 -> 0002` aplicada com sucesso no PostgreSQL de integração.

## Preocupações

- Um conflito local após o GitHub criar o repositório deixa o condomínio
  `FAILED`, mas o repositório remoto pode ficar órfão porque o gateway ainda não
  oferece operação compensatória de exclusão.
- Registros `PENDING` causados por resultado incerto exigirão reconciliação
  posterior.
- Registros `FAILED` mantêm a reserva do slug; uma nova tentativa exige fluxo
  explícito de reconciliação ou liberação, em vez de retry cego.
- Permanecem os avisos preexistentes da chave HMAC de desenvolvimento com menos
  de 32 bytes.

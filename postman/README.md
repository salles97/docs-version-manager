# Postman — doc-version-manager

Arquivos para importar e validar a API localmente.

## Arquivos

| Arquivo | Descrição |
|---------|-----------|
| `doc-version-manager.postman_collection.json` | Collection v2.1 com todos os endpoints |
| `doc-version-manager.postman_environment.json` | Environment local com credenciais placeholder |

## Importação no Postman

1. Abra o Postman (desktop ou web).
2. **Import** → arraste os dois arquivos JSON ou selecione via **Upload Files**.
3. Selecione o environment **doc-version-manager Local** no canto superior direito.
4. Ajuste `email` e `password` no environment conforme o admin criado no bootstrap:

   ```bash
   python -m doc_version_manager.auth.bootstrap create-admin --email admin@example.com --password change-me
   ```

5. (Opcional) Para autenticação por credencial de serviço, crie a chave e preencha `apiKey` no environment:

   ```bash
   python -m doc_version_manager.auth.bootstrap create-service --name meu-servico --api-key sua-chave-secreta
   ```

   Use o header `X-Api-Key: {{apiKey}}` em vez do Bearer (não envie ambos).

## Pré-requisitos

- API rodando em `http://localhost:8000` (ex.: `uvicorn doc_version_manager.main:app --reload`)
- Banco migrado e admin bootstrap criado
- GitHub configurado no `.env` para criar condomínios e publicar versões

## Ordem sugerida de execução

Execute na ordem abaixo na primeira vez; requests subsequentes reutilizam variáveis salvas pelos scripts de teste.

| # | Pasta | Request | Salva variável |
|---|-------|---------|----------------|
| 1 | Health | Health Check | — |
| 2 | Health | Readiness Check | — |
| 3 | Auth | Login | `accessToken`, `principalId` |
| 4 | Auth | Criar Usuário *(opcional)* | `newUserId` |
| 5 | Condomínios | Criar Condomínio | `condominioId` |
| 6 | Condomínios | Listar Condomínios | `condominioId` *(se vazio)* |
| 7 | Condomínios | Conceder Acesso *(opcional)* | — |
| 8 | Pacotes e Documentos | Criar Pacote | `pacoteId` |
| 9 | Pacotes e Documentos | Criar Documento | `documentoId` |
| 10 | Versões | Publicar Versão | `versaoNumero` |
| 11 | Versões | Listar Versões | `versaoNumero` |
| 12 | Versões | Detalhe da Versão | — |
| 13 | Versões | Download da Versão | — |
| 14 | Versões | Restaurar Versão | `versaoNumero` *(nova)* |

> **Publicar Versão:** selecione um arquivo local no campo `file` (ex.: `.txt`) antes de enviar.

## Endpoints mapeados

Rotas confirmadas em `src/doc_version_manager`:

| Método | Path |
|--------|------|
| GET | `/health` |
| GET | `/ready` |
| POST | `/auth/token` |
| POST | `/auth/users` |
| POST | `/condominios` |
| GET | `/condominios` |
| POST | `/condominios/{id}/acessos` |
| POST | `/condominios/{id}/pacotes` |
| GET | `/condominios/{id}/pacotes` |
| POST | `/pacotes/{id}/documentos` |
| GET | `/pacotes/{id}/documentos` |
| POST | `/documentos/{id}/versoes` *(multipart)* |
| GET | `/documentos/{id}/versoes` |
| GET | `/documentos/{id}/versoes/{numero}` |
| GET | `/documentos/{id}/versoes/{numero}/download` |
| POST | `/documentos/{id}/versoes/{numero}/restaurar` |

A API não expõe update/delete de condomínios — apenas criação, listagem e concessão de acesso.

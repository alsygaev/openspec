---
name: openspec-reverse-spec
description: "Восстановить основные спецификации по наблюдаемому поведению, сопоставив код и документацию."
---

# /opsx-reverse-spec

Прочитайте `openspec/config.yaml`, `openspec/harness/workflow.md` и `openspec/harness/operations/reverse-spec.md`. Выполните процедуру `reverse-spec` с аргументами пользователя. Определите границы через `python3 openspec/harness/run.py inspect` или вручную по `openspec/harness/profiles.json`. Примените `openspec/harness/quality.md` к результату. Сохраняйте режим документации до явного запроса на реализацию.

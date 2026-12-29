---
description: "Проверить качество комплекта, покрытие сценариев и соответствие реализации требованиям."
---

Используйте навык `openspec-verify-change`. Если загрузка навыков недоступна, следуйте этому порядку.

Прочитайте `openspec/config.yaml`, `openspec/harness/workflow.md` и `openspec/harness/operations/verify.md`. Выполните процедуру `verify` с аргументами пользователя. Определите границы через `python3 openspec/harness/run.py inspect` или вручную по `openspec/harness/profiles.json`. Примените `openspec/harness/quality.md` к результату. Сохраняйте режим документации до явного запроса на реализацию.

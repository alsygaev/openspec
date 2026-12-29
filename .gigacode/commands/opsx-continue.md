---
description: "Создать один следующий готовый артефакт активного изменения OpenSpec."
---

Используйте навык `openspec-continue-change`. Если загрузка навыков недоступна, следуйте этому порядку.

Прочитайте `openspec/config.yaml`, `openspec/harness/workflow.md` и `openspec/harness/operations/continue.md`. Выполните процедуру `continue` с аргументами пользователя. Определите границы через `python3 openspec/harness/run.py inspect` или вручную по `openspec/harness/profiles.json`. Примените `openspec/harness/quality.md` к результату. Сохраняйте режим документации до явного запроса на реализацию.

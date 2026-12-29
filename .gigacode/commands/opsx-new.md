---
description: "Начать изменение OpenSpec и подготовить первый шаг без реализации."
---

Используйте навык `openspec-new-change`. Если загрузка навыков недоступна, следуйте этому порядку.

Прочитайте `openspec/config.yaml`, `openspec/harness/workflow.md` и `openspec/harness/operations/new.md`. Выполните процедуру `new` с аргументами пользователя. Определите границы через `python3 openspec/harness/run.py inspect` или вручную по `openspec/harness/profiles.json`. Примените `openspec/harness/quality.md` к результату. Сохраняйте режим документации до явного запроса на реализацию.

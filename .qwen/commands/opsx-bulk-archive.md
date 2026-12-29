---
description: "Проверить и архивировать группу завершённых изменений с учётом зависимостей."
---

Используйте навык `openspec-bulk-archive-change`. Если загрузка навыков недоступна, следуйте этому порядку.

Прочитайте `openspec/config.yaml`, `openspec/harness/workflow.md` и `openspec/harness/operations/bulk-archive.md`. Выполните процедуру `bulk-archive` с аргументами пользователя. Определите границы через `python3 openspec/harness/run.py inspect` или вручную по `openspec/harness/profiles.json`. Примените `openspec/harness/quality.md` к результату. Сохраняйте режим документации до явного запроса на реализацию.

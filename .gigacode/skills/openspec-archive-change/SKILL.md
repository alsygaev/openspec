---
name: openspec-archive-change
description: "Архивировать одно проверенное изменение и согласовать основные спецификации."
---

# /opsx-archive

Прочитайте `openspec/config.yaml`, `openspec/harness/workflow.md` и `openspec/harness/operations/archive.md`. Выполните процедуру `archive` с аргументами пользователя. Определите границы через `python3 openspec/harness/run.py inspect` или вручную по `openspec/harness/profiles.json`. Примените `openspec/harness/quality.md` к результату. Сохраняйте режим документации до явного запроса на реализацию.

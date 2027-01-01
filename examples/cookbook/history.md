# Аудит истории карточки

Примеры выполняются внутри асинхронной функции с авторизованным `client`. Подставьте ID доступной карточки.

## Кто изменил сделку

`get_history_data` читает одну страницу `/history/data`. В журнале встречаются разные типы записей. Выберем наборы изменений и запросим отдельную карточку только при известном расхождении со счётчиком.

```python
from megaplan_sdk import Changeset

page = await client.deals.get_history_data(deal_id=219, limit=50)
for entry in page:
    if not isinstance(entry, Changeset):
        continue
    if entry.id and (entry.changes_count or 0) > len(entry.changes or []):
        entry = await client.history.get_changeset(changeset_id=entry.id)
    for change in entry.changes or []:
        author = change.author or entry.author
        print(author.id if author else None, change.time_created or entry.time_created,
              change.field, change.old_value, change.new_value)
```

Даже отдельная карточка может не содержать всех изменений. Отсутствие автора не доказывает, что действие выполнил робот. Для исходных словарей передайте `raw=True`. Имена параметров ID у остальных ресурсов — `task_id`, `project_id`, `todo_id` и `contractor_id`. Для контрагентов можно указать `content_type="ContractorCompany"` или `content_type="ContractorHuman"`.

## Статусы и ответственные

```python
async for change in client.deals.iterate_field_changes(deal_id=219, field="state"):
    print(change.old_value, change.new_value)

async for change in client.tasks.iterate_field_changes(task_id=77, limit=100):
    if change.field in {"status", "responsible"}:
        print(change.field, change.old_value, change.new_value)
```

Сверьте имена с полем `field` в вашем журнале. Сравнение точное, с учётом регистра. При `field=None` итератор выдаёт все встроенные `FieldChange` в порядке сервера. Он читает обычный `/history` и не догружает карточки. `limit` задаёт число записей журнала на странице. Число изменений может отличаться.

## Повторная синхронизация

Сохраняйте набор целиком по ключу из типа и ID карточки и ID набора. Так повторная обработка не создаст дублей и не потеряет несколько изменений одного поля в одном наборе. В примере роль хранилища выполняет словарь.

```python
records = {}
async for entry in client.deals.iterate_history(deal_id=219):
    if isinstance(entry, Changeset) and entry.id is not None:
        records[("deal", 219, entry.id)] = entry
```

Порядок по времени не гарантирован. Повтор пары `contentType` и ID в конце полной страницы вызывает `MegaplanError` до выдачи этой страницы. Если у последней записи нет ID, обход завершится после страницы. Не отмечайте такую выгрузку как полную. Защита от циклов не устраняет пересечения страниц.

Для событий связей `get_link_events` применяет `since_id` и `since_time` одновременно, обе границы строгие. При заданном времени записи без времени пропускаются. Две даты с часовыми поясами сравниваются по моменту времени, две без пояса — по местному времени без преобразования. Если пояс есть только у одной даты или дату не удалось разобрать, SDK сравнивает исходные строки. При разных форматах такой порядок может отличаться от хронологического.

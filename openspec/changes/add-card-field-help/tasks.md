# Tasks

## 1. Подсказки полей карточки

- [x] 1.1 Добавить `help`-тексты в `retail.marketplace.mapping` для `connection_id`, `external_offer_id`, `external_product_id`, `external_sku`, `external_barcode`, `external_name`, `marketplace_name`, `product_id` согласно design.md; проверить тестом, что у каждого из этих полей `help` непустой.
- [x] 1.2 Добавить `help`-тексты для `description_category_id`, `type_id`, `category_id`, `vat_rate`, `image_urls`, `primary_image_url`, `new_offer_id`, `archived`, `visibility`, `moderation_state`, `sync_error`, `last_synced_at`; проверить тестом, что подсказки сохранены в модели и доступны через `fields_get`.
- [x] 1.3 Обновить существующие подсказки `marketplace_name`, `image_urls`, `new_offer_id` под формулировки из design.md; проверить тестом, что текст не пустой и содержит ключевые слова (например, «Ozon», «URL», «артикул»).

## 2. Подсказки атрибутов карточки

- [x] 2.1 Добавить `help`-тексты в `retail.marketplace.card.attribute` для `attribute_id`, `dictionary_value_id`, `value`; проверить тестом, что все три поля имеют непустой `help`.

## 3. Подсказки в форме карточки

- [x] 3.1 Добавить в начало формы `marketplace_mapping.form` компактный блок-инструкцию «Как заполнить карточку» с 5 шагами; проверить тестом `test_views`, что форма открывается и блок присутствует в архитектуре представления.
- [x] 3.2 Добавить `placeholder` для `external_offer_id`, `description_category_id`, `type_id`, `new_offer_id` и проверить тестом, что представление содержит соответствующие атрибуты.
- [x] 3.3 Проверить, что подсказки не ломают существующие тесты формы и списка карточек; прогнать `test_views` и убедиться, что все тесты проходят.

## 4. Документация

- [x] 4.1 Добавить в `addons/retail_marketplace/README.md` краткий раздел «Создание карточки: что заполнять» с объяснением Offer ID, product_id, SKU, штрихкода, категории/типа и НДС; проверить, что команды и шаги соответствуют текущему интерфейсу.

## 5. Интеграционная проверка

- [x] 5.1 Прогнать `--test-tags /retail_marketplace` после обновления модуля и убедиться, что все тесты зелёные, а `openspec validate --strict` проходит.

## Workflow follow-up

- Архивировать изменение после прохождения ревью.
- Проверить итоговые артефакты после архивации.

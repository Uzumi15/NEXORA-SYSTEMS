from django.db import migrations

SQL = """
CREATE TABLE pages (id INTEGER PRIMARY KEY, title TEXT NOT NULL, body TEXT NOT NULL);
CREATE TABLE categories (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL, description TEXT, active INTEGER DEFAULT 1);
CREATE TABLE products (id INTEGER PRIMARY KEY AUTOINCREMENT, category INTEGER NOT NULL REFERENCES categories(id),
 name TEXT UNIQUE NOT NULL, description TEXT, specs TEXT, image TEXT DEFAULT '', kind TEXT, active INTEGER DEFAULT 1, featured INTEGER DEFAULT 0);
CREATE TABLE customers (id INTEGER PRIMARY KEY, name TEXT, email TEXT, phone TEXT, archived INTEGER DEFAULT 0, created INTEGER);
CREATE TABLE customer_lookup (email_hmac TEXT PRIMARY KEY, customer INTEGER UNIQUE NOT NULL REFERENCES customers(id));
CREATE TABLE orders (id INTEGER PRIMARY KEY, customer INTEGER NOT NULL REFERENCES customers(id),
 product INTEGER REFERENCES products(id), owner INTEGER REFERENCES auth_user(id), message TEXT,
 status TEXT CHECK(status IN ('NEW','ASSIGNED','IN_PROGRESS','COMPLETED','CANCELLED')) DEFAULT 'NEW',
 created INTEGER, due INTEGER, completed INTEGER, archived INTEGER DEFAULT 0);
CREATE INDEX queue ON orders(owner,archived,due);
CREATE INDEX clients ON orders(customer);
CREATE TABLE status_history (id INTEGER PRIMARY KEY, ticket INTEGER REFERENCES orders(id), actor INTEGER, at INTEGER, old TEXT, new TEXT, reason TEXT);
CREATE TABLE assignment_history (id INTEGER PRIMARY KEY, ticket INTEGER REFERENCES orders(id), actor INTEGER, at INTEGER, old INTEGER, new INTEGER, reason TEXT);
CREATE TABLE notes (id INTEGER PRIMARY KEY, ticket INTEGER REFERENCES orders(id), customer INTEGER REFERENCES customers(id), author INTEGER, body TEXT, at INTEGER, archived INTEGER DEFAULT 0, CHECK((ticket IS NULL) != (customer IS NULL)));
CREATE TABLE reviews (id INTEGER PRIMARY KEY, ticket INTEGER UNIQUE REFERENCES orders(id), candidate TEXT, decision TEXT, actor INTEGER, at INTEGER, reason TEXT);
CREATE TABLE alerts (id INTEGER PRIMARY KEY, recipient INTEGER, ticket INTEGER REFERENCES orders(id), event TEXT, at INTEGER, seen INTEGER, token TEXT UNIQUE);
CREATE TABLE audit (id INTEGER PRIMARY KEY, actor INTEGER, event TEXT, entity TEXT, ref INTEGER, at INTEGER);
CREATE TABLE versions (id INTEGER PRIMARY KEY, entity TEXT, ref INTEGER, data TEXT, actor INTEGER, at INTEGER);
CREATE TABLE grants (id INTEGER PRIMARY KEY, recipient INTEGER, actor INTEGER, ticket INTEGER REFERENCES orders(id), power TEXT, at INTEGER, expires INTEGER, revoked INTEGER, reason TEXT);
CREATE TABLE deletion_requests (id INTEGER PRIMARY KEY, entity TEXT, ref INTEGER, actor INTEGER, reason TEXT, at INTEGER, decision TEXT, reviewer INTEGER, reviewed INTEGER);
CREATE TABLE factors (id INTEGER PRIMARY KEY REFERENCES auth_user(id), seed TEXT, last INTEGER);
CREATE TABLE attempts (id INTEGER PRIMARY KEY, token TEXT, at INTEGER);
CREATE INDEX limits ON attempts(token,at);
INSERT INTO pages VALUES
(1,'Инфраструктура для бизнеса','Проектируем и внедряем ИТ-системы. От подбора серверов до запуска частного облака и поддержки вашей команды.'),
(2,'О компании','NEXORA SYSTEMS объединяет инженеров по сетям, вычислительным системам и хранению данных. Помогаем планировать инфраструктуру, внедрять её и поддерживать после запуска.'),
(3,'Контакты','hello@nexora.example
Пн — Пт, с 09:00 до 18:00
Екатеринбург, UTC+5'),
(4,'Обработка персональных данных','Демонстрационная версия. Используйте вымышленные контакты. Имя, телефон, почта и сообщение сохраняются локально для обработки заявки сотрудниками. Для уточнения или удаления данных обратитесь к администратору.'),
(5,'Как мы работаем','Изучаем задачи и нагрузку
Согласуем конфигурацию и бюджет
Внедряем систему и передаём документацию');
INSERT INTO categories(name,description) VALUES
('Серверы','Вычислительные узлы и хранение данных'),('Сети','Связь между офисами и площадками'),('Облако','Виртуализация и сопровождение');
INSERT INTO products(category,name,description,specs,kind,featured) VALUES
(1,'Сервер NX Core','Стоечная платформа для баз данных и виртуальных машин.','Формат: 2U
Память: до 512 ГБ ECC
Диски: 8 отсеков NVMe','Товар',1),
(2,'Коммутатор NX Link','Управляемый коммутатор для серверов и рабочих мест.','24 порта Ethernet
4 порта SFP+','Товар',1),
(3,'Частное облако','Развернём виртуальную среду на вашей площадке.','Анализ нагрузки
Миграция сервисов
Мониторинг','Услуга',1),
(1,'Хранилище NX Vault','Общее пространство для файлов и резервных копий команд.','12 отсеков
Поддержка RAID','Товар',0),
(2,'Проектирование сети','Подготовим схему подключения офисов с учётом роста числа рабочих мест.','План портов
Спецификация оборудования','Услуга',0),
(3,'Поддержка систем','Настроим наблюдение за состоянием сервисов и регламент обслуживания.','Контроль доступности
Отчёты и консультации','Услуга',0);
"""


def roles(apps, schema_editor):
    for role in ("admin", "manager", "catalog", "auditor"):
        apps.get_model("auth", "Group").objects.get_or_create(name=role)


class Migration(migrations.Migration):
    initial = True
    dependencies = [("auth", "0012_alter_user_first_name_max_length")]
    operations = [migrations.RunSQL(SQL), migrations.RunPython(roles)]

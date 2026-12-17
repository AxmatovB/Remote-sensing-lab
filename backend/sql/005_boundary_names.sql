-- Eslatma: bu faylda foiz belgisi ishlatmang (psycopg uni parametr deb o'qiydi).
-- Ma'muriy chegaralar: uch tildagi nomlar (UI uz/ru/en) va manba ichidagi asl nom.
ALTER TABLE admin_boundary ADD COLUMN IF NOT EXISTS name_ru text;
ALTER TABLE admin_boundary ADD COLUMN IF NOT EXISTS name_local text;
CREATE INDEX IF NOT EXISTS admin_boundary_name_ru_idx ON admin_boundary (lower(name_ru));

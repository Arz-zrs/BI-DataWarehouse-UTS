```bash
# init container
docker-compose up -d

docker exec -i nusantara_postgres psql -U dba_admin -d dw_db  < sql/01_dw_core.sql
docker exec -i nusantara_postgres psql -U dba_admin -d dw_db  < sql/02_dw_seed.sql
docker exec -i nusantara_postgres psql -U dba_admin -d dw_db  < sql/03_staging.sql
docker exec -i nusantara_postgres psql -U dba_admin -d pms_db < sql/04_pms_oltp.sql
docker exec -i nusantara_postgres psql -U dba_admin -d postgres < sql/05_grants.sql

docker exec -it nusantara_postgres psql -U dba_admin -d dw_db -c \
"SELECT count(*) AS dates FROM dw.dim_date;
 SELECT count(*) AS partitions FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
 WHERE n.nspname='dw' AND c.relispartition;"


```
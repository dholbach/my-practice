#!/bin/sh
docker exec -i my-practice-db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -At' < ~/c3.sql

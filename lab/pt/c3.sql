select rolname, rolsuper, rolcreaterole, rolcreatedb from pg_roles where rolname !~ '^pg_';
select 'file/program privileges: ' || string_agg(rolname, ',') from pg_roles where pg_has_role(current_user, oid, 'member') and rolname in ('pg_read_server_files','pg_write_server_files','pg_execute_server_program');
select 'tables owned by app role: ' || count(*) from pg_tables where schemaname='public' and tableowner = current_user;

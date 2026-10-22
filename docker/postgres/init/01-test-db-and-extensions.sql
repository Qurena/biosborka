-- Выполняется при первом создании тома: расширение pgvector и отдельная БД для тестов.
CREATE EXTENSION IF NOT EXISTS vector;

CREATE DATABASE alpha_hack_test OWNER alpha_hack;
\connect alpha_hack_test
CREATE EXTENSION IF NOT EXISTS vector;

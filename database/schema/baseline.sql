-- Baseline do schema (tabelas base) do banco de precos.
--
-- Derivado do banco DEV por consultas somente-leitura a information_schema/pg_catalog
-- (pg_dump nao estava disponivel) e revisado: sem OWNER, sem privilegios, sem dados.
-- Idempotente: pode ser aplicado varias vezes (CREATE ... IF NOT EXISTS).
-- Complementos aplicados depois por tools/preparar_banco.py:
--   * views v_preco_atual / v_historico_diario (tools/migrar_historico_precos_dev.py)
--   * sites e tipos de produto (tools/inserir_sites_dev.py, inserir_tipos_produto_dev.py)
--
-- Nao usar o caractere de dois-pontos duplo nem o simbolo de percentual neste arquivo:
-- ele e executado diretamente pelo driver (exec_driver_sql).

DO $$
BEGIN
    CREATE TYPE public.status_execucao AS ENUM ('sucesso', 'falha', 'parcial');
EXCEPTION WHEN duplicate_object THEN
    NULL;
END
$$;

CREATE TABLE IF NOT EXISTS public.sites (
    id_site   serial PRIMARY KEY,
    nome_site varchar(100) NOT NULL UNIQUE,
    link      varchar(500) NOT NULL,
    ativo     boolean NOT NULL DEFAULT true
);

CREATE TABLE IF NOT EXISTS public.tipos_produto (
    id_tipo_produto    serial PRIMARY KEY,
    tipo_produto       varchar(100) NOT NULL UNIQUE,
    ativo              boolean NOT NULL DEFAULT true,
    categoria_template varchar(30)
);

CREATE TABLE IF NOT EXISTS public.marcas (
    id_marca   serial PRIMARY KEY,
    nome_marca varchar(100) NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS public.produtos_catalogo (
    id              serial PRIMARY KEY,
    nome_padrao     varchar(255) NOT NULL,
    id_tipo_produto integer NOT NULL REFERENCES public.tipos_produto (id_tipo_produto),
    id_marca        integer NOT NULL REFERENCES public.marcas (id_marca)
);

CREATE TABLE IF NOT EXISTS public.pesquisa_preco (
    id              serial PRIMARY KEY,
    id_site         integer NOT NULL REFERENCES public.sites (id_site),
    id_tipo_produto integer NOT NULL REFERENCES public.tipos_produto (id_tipo_produto),
    nome_produto    varchar(255) NOT NULL,
    marca           varchar(100),
    preco           numeric(10, 2) NOT NULL,
    data_pesquisa   timestamp without time zone NOT NULL DEFAULT now(),
    url_produto     text,
    disponivel      boolean,
    preco_original  numeric(12, 2)
);

CREATE INDEX IF NOT EXISTS idx_pesquisa_preco_data_pesquisa ON public.pesquisa_preco (data_pesquisa);
CREATE INDEX IF NOT EXISTS idx_pesquisa_preco_nome_produto ON public.pesquisa_preco (nome_produto);
CREATE INDEX IF NOT EXISTS idx_pesquisa_preco_site_nome_data ON public.pesquisa_preco (id_site, nome_produto, data_pesquisa);
CREATE INDEX IF NOT EXISTS idx_pesquisa_preco_site_tipo ON public.pesquisa_preco (id_site, id_tipo_produto);

CREATE TABLE IF NOT EXISTS public.resumo_pesquisa (
    id                    serial PRIMARY KEY,
    id_site               integer NOT NULL REFERENCES public.sites (id_site),
    id_tipo_produto       integer NOT NULL REFERENCES public.tipos_produto (id_tipo_produto),
    quantidade_pesquisada integer NOT NULL DEFAULT 0,
    ultima_data_pesquisada timestamp without time zone,
    UNIQUE (id_site, id_tipo_produto)
);

CREATE TABLE IF NOT EXISTS public.execucao_scraper (
    id              serial PRIMARY KEY,
    id_site         integer NOT NULL REFERENCES public.sites (id_site),
    id_tipo_produto integer NOT NULL REFERENCES public.tipos_produto (id_tipo_produto),
    iniciado_em     timestamp without time zone NOT NULL DEFAULT now(),
    finalizado_em   timestamp without time zone,
    status          public.status_execucao NOT NULL,
    itens_coletados integer,
    mensagem_erro   text
);

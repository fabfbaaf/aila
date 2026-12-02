-- 旧客户端缺少这两个字段时，保留已有的历史和归档状态。
alter table memories add column history text not null default '[]';
alter table memories add column archived_at timestamptz;

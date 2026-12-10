-- 工程时序（4D）状态内核：7 张表
-- 兼容 MySQL 5.7（不使用窗口函数、CTE、CHECK 约束）
-- 时间一律 epoch 毫秒（BIGINT），应用层负责 +08:00 显示换算
-- 设计依据：四维时序 v2 + 审阅意见 P0-1..P0-6

CREATE TABLE IF NOT EXISTS `eng_object` (
  `id`            VARCHAR(64)  NOT NULL,
  `type`          VARCHAR(32)  NOT NULL COMMENT 'level/stope/fill/support/drift/muck_point/equipment/monitor',
  `name`          VARCHAR(128) NOT NULL,
  `parent_id`     VARCHAR(64)  NULL,
  `level_z`       DOUBLE       NULL COMMENT '所属中段底板标高（m，负值向下）',
  `geom_type`     VARCHAR(32)  NOT NULL COMMENT 'obb/prism/drift_chainage/support_set/fill_body/point',
  `geom_params`   JSON         NOT NULL,
  `geom_source`   VARCHAR(16)  NOT NULL DEFAULT 'placeholder' COMMENT 'model/outline/design/placeholder',
  `links`         JSON         NULL COMMENT '跨模块关联，如 {"muck_point":"M1","blasting_event":"xx"}',
  `attrs`         JSON         NULL COMMENT 'design_t/height_m/volume_m3/count/step/grade_pct 等',
  `created_at_ms` BIGINT       NOT NULL,
  PRIMARY KEY (`id`),
  KEY `idx_type_level` (`type`, `level_z`),
  KEY `idx_parent` (`parent_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='工程对象台账';

CREATE TABLE IF NOT EXISTS `eng_object_head` (
  `object_id`       VARCHAR(64) NOT NULL,
  `last_event_seq`  BIGINT      NOT NULL DEFAULT 0,
  `event_count`     INT         NOT NULL DEFAULT 0,
  `proj_hash`       CHAR(64)    NULL COMMENT '当前投影结果哈希（sha256）',
  `projected_at_ms` BIGINT      NULL,
  `violation_count` INT         NOT NULL DEFAULT 0,
  PRIMARY KEY (`object_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='对象投影头（行锁 + 一致性审计）';

CREATE TABLE IF NOT EXISTS `eng_event` (
  `event_id`       VARCHAR(64) NOT NULL,
  `seq`            BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '入库序号，仅作稳定排序，不作跨库引用',
  `object_id`      VARCHAR(64) NOT NULL,
  `type`           VARCHAR(64) NOT NULL,
  `ts_ms`          BIGINT      NOT NULL COMMENT '有效时间（工程发生时间）',
  `eff_from_ms`    BIGINT      NULL COMMENT '更正事件的回溯起点',
  `payload`        JSON        NULL,
  `source`         VARCHAR(32) NOT NULL COMMENT 'shift_report/blast/fill/support/dispatch/manual/correct/seed/import',
  `data_quality`   VARCHAR(16) NOT NULL DEFAULT 'reported' COMMENT 'measured/reported/demo',
  `dedup_key`      VARCHAR(160) NULL COMMENT '业务幂等键（班报号+对象+工序）',
  `recorded_at_ms` BIGINT      NOT NULL COMMENT '记录时间（系统何时知道）',
  PRIMARY KEY (`event_id`),
  UNIQUE KEY `uk_seq` (`seq`),
  UNIQUE KEY `uk_dedup` (`object_id`, `dedup_key`),
  KEY `idx_obj_ts` (`object_id`, `ts_ms`),
  KEY `idx_type_ts` (`type`, `ts_ms`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='工程事件流（只追加）';

CREATE TABLE IF NOT EXISTS `eng_state` (
  `id`              BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `object_id`       VARCHAR(64) NOT NULL,
  `valid_from_ms`   BIGINT      NOT NULL,
  `valid_to_ms`     BIGINT      NULL,
  `stage`           VARCHAR(32) NOT NULL,
  `progress_from`   DOUBLE      NOT NULL DEFAULT 0 COMMENT '区间起点进度 0..1',
  `unit`            VARCHAR(16) NULL,
  `attrs`           JSON        NULL,
  `data_quality`    VARCHAR(16) NOT NULL DEFAULT 'reported',
  `tx_from_ms`      BIGINT      NOT NULL COMMENT '该区间被知晓的时间',
  `tx_to_ms`        BIGINT      NULL COMMENT '被取代的时间；NULL 表示当前有效',
  `source_event_id` VARCHAR(64) NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_state` (`object_id`, `valid_from_ms`, `tx_from_ms`),
  KEY `idx_obj_valid` (`object_id`, `tx_to_ms`, `valid_from_ms`),
  KEY `idx_current` (`tx_to_ms`, `valid_to_ms`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='工程状态区间（双时态）';

CREATE TABLE IF NOT EXISTS `eng_baseline` (
  `name`          VARCHAR(32) NOT NULL,
  `label`         VARCHAR(64) NOT NULL,
  `approved_at_ms` BIGINT     NOT NULL,
  `is_active`     TINYINT(1)  NOT NULL DEFAULT 0,
  PRIMARY KEY (`name`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='计划基线版本';

CREATE TABLE IF NOT EXISTS `eng_plan_stage` (
  `id`             BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `object_id`      VARCHAR(64) NOT NULL,
  `baseline`       VARCHAR(32) NOT NULL DEFAULT 'v1',
  `stage`          VARCHAR(32) NOT NULL,
  `plan_from_ms`   BIGINT      NOT NULL,
  `plan_to_ms`     BIGINT      NOT NULL,
  `progress_from`  DOUBLE      NOT NULL DEFAULT 0,
  `progress_to`    DOUBLE      NOT NULL DEFAULT 1,
  `planned_total`  DOUBLE      NOT NULL DEFAULT 1 COMMENT '本阶段计划总量（t/m/m3/根）',
  `unit`           VARCHAR(16) NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_plan` (`object_id`, `baseline`, `stage`, `plan_from_ms`),
  KEY `idx_plan_time` (`object_id`, `baseline`, `plan_from_ms`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='分阶段计划基线';

CREATE TABLE IF NOT EXISTS `eng_violation` (
  `id`            BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `object_id`     VARCHAR(64) NOT NULL,
  `event_id`      VARCHAR(64) NULL,
  `kind`          VARCHAR(32) NOT NULL COMMENT 'unknown_type/backward_stage/cum_regress/over_muck/fill_without_start 等',
  `detail`        JSON        NULL,
  `created_at_ms` BIGINT      NOT NULL,
  PRIMARY KEY (`id`),
  KEY `idx_obj_kind` (`object_id`, `kind`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='归约违规记录';

-- 地应力实测数据表（T2：静动结合的数据底座）
-- 数据来源：《阿舍勒铜矿三期开采地应力现场测试与岩石力学试验研究》(2021-10) 表 5-4/5-7
-- 坐标约定：z_m = 矿区标高（mine 系 z 值，埋深 = 940 - 标高）
CREATE TABLE IF NOT EXISTS `geostress_measured` (
  `id` INT AUTO_INCREMENT PRIMARY KEY,
  `level_name`    VARCHAR(32)  NOT NULL COMMENT '中段名，如 -100',
  `z_m`           DOUBLE NOT NULL COMMENT '矿区标高(mine系z)',
  `depth_m`       DOUBLE NOT NULL COMMENT '埋深(m)',
  `s1_mpa`        DOUBLE NOT NULL COMMENT '最大主应力 σ1',
  `s1_dip_deg`    DOUBLE NOT NULL COMMENT 'σ1 倾角',
  `s1_azimuth_deg` DOUBLE NOT NULL COMMENT 'σ1 方位角(从北顺时针)',
  `s2_mpa`        DOUBLE NULL COMMENT '中间主应力',
  `s3_mpa`        DOUBLE NULL COMMENT '最小主应力',
  `e_gpa`         DOUBLE NULL COMMENT '变形模量',
  `nu`            DOUBLE NULL COMMENT '泊松比',
  `method`        VARCHAR(32)  NULL COMMENT '解除法/Kaiser',
  `source_ref`    VARCHAR(128) NULL COMMENT '报告页码/表号',
  `created_at_ms` BIGINT NOT NULL,
  KEY `idx_z` (`z_m`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='地应力现场实测点';

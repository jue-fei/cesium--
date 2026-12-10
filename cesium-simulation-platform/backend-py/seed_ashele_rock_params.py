#!/usr/bin/env python3
"""补齐阿舍勒铜矿三期三种岩性的岩体参数（爆破模拟用）。

数据来源：
- 长沙矿山研究院《阿舍勒铜矿三期开采地应力现场测试与岩石力学试验研究》，2021-10
- 表2-3：完整岩石试样参数（密度、E、UCS、抗拉、泊松比）
- 表3-15/3-16：RQD/RMR/Q、岩体折减参数（用于 KCO 的 RMD/RDI/HF 初值）
- P/S 波速为按 E、ν、ρ 的各向同性弹性公式估算值，非现场实测

说明：
- 现有 `岩体参数参考` 字典中的 E/UCS 为完整岩石量级，本脚本与其口径一致；
  若用于岩体波场/数值模拟，请改用表3-16 的岩体 E/σc
  （凝灰岩 4.4 GPa/1.9 MPa、黄铁矿 10.7 GPa/4.6 MPa、铜硫矿 11.9 GPa/12.7 MPa）。
- 脚本同时兼容旧库 `岩体参数参考` 与新库 `rock_params`，按实际存在的表写入。

用法：
    cd backend-py
    .venv\\Scripts\\python.exe seed_ashele_rock_params.py
"""

import os
import sys

import pymysql


# 岩体类型, 密度 kg/m3, E GPa, UCS MPa, 抗拉 MPa, Vp m/s, Vs m/s, 泊松比, 内摩擦角 °
ROCKS = [
    ("阿舍勒凝灰岩", 2777, 47.51, 54.27, 6.83, 4620, 2600, 0.27, 27.7),
    ("阿舍勒黄铁矿", 3243, 33.54, 51.41, 6.77, 3790, 1990, 0.31, 29.1),
    ("阿舍勒铜硫矿", 4751, 78.03, 178.44, 11.54, 4270, 2620, 0.20, 22.6),
]

# 新库 rock_params 的 rock_type 键
NEW_KEYS = {
    "阿舍勒凝灰岩": "ashele_tuff",
    "阿舍勒黄铁矿": "ashele_pyrite",
    "阿舍勒铜硫矿": "ashele_copper_sulfur",
}


def load_env():
    env = {}
    env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if not os.path.exists(env_path):
        return env
    with open(env_path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            env[key.strip()] = value.strip()
    return env


def table_exists(cursor, table):
    cursor.execute("SHOW TABLES LIKE %s", (table,))
    return cursor.fetchone() is not None


def column_exists(cursor, table, column):
    cursor.execute(
        "SELECT 1 FROM information_schema.COLUMNS "
        "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s AND COLUMN_NAME = %s",
        (table, column),
    )
    return cursor.fetchone() is not None


def seed_legacy(cursor):
    sql = """
        INSERT INTO `岩体参数参考`
        (`岩体类型`, `密度_kgm3`, `弹性模量_GPa`, `抗压强度_MPa`, `抗拉强度_MPa`,
         `P波波速_ms`, `S波波速_ms`, `泊松比`, `内摩擦角_度`)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON DUPLICATE KEY UPDATE
        `密度_kgm3` = VALUES(`密度_kgm3`),
        `弹性模量_GPa` = VALUES(`弹性模量_GPa`),
        `抗压强度_MPa` = VALUES(`抗压强度_MPa`),
        `抗拉强度_MPa` = VALUES(`抗拉强度_MPa`),
        `P波波速_ms` = VALUES(`P波波速_ms`),
        `S波波速_ms` = VALUES(`S波波速_ms`),
        `泊松比` = VALUES(`泊松比`),
        `内摩擦角_度` = VALUES(`内摩擦角_度`)
    """
    for rock in ROCKS:
        cursor.execute(sql, rock)
    return len(ROCKS)


def seed_new(cursor):
    # 新库补齐泊松比与抗拉强度列（幂等）
    if not column_exists(cursor, "rock_params", "poisson_ratio"):
        cursor.execute(
            "ALTER TABLE `rock_params` ADD COLUMN `poisson_ratio` DOUBLE NOT NULL DEFAULT 0.25 "
            "COMMENT '泊松比' AFTER `compressive_strength`"
        )
    if not column_exists(cursor, "rock_params", "tensile_strength"):
        cursor.execute(
            "ALTER TABLE `rock_params` ADD COLUMN `tensile_strength` DOUBLE NULL "
            "COMMENT '抗拉强度(Pa)' AFTER `poisson_ratio`"
        )

    sql = """
        INSERT INTO `rock_params`
        (`rock_type`, `density`, `youngs_modulus`, `compressive_strength`,
         `poisson_ratio`, `tensile_strength`, `p_wave_speed`, `s_wave_speed`)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        ON DUPLICATE KEY UPDATE
        `density` = VALUES(`density`),
        `youngs_modulus` = VALUES(`youngs_modulus`),
        `compressive_strength` = VALUES(`compressive_strength`),
        `poisson_ratio` = VALUES(`poisson_ratio`),
        `tensile_strength` = VALUES(`tensile_strength`),
        `p_wave_speed` = VALUES(`p_wave_speed`),
        `s_wave_speed` = VALUES(`s_wave_speed`)
    """
    for name, density, youngs_gpa, ucs_mpa, tensile_mpa, vp, vs, nu, _phi in ROCKS:
        cursor.execute(
            sql,
            (
                NEW_KEYS[name],
                density,
                youngs_gpa * 1e9,
                ucs_mpa * 1e6,
                nu,
                tensile_mpa * 1e6,
                vp,
                vs,
            ),
        )
    return len(ROCKS)


def main():
    env = load_env()
    try:
        conn = pymysql.connect(
            host=env.get("DB_HOST", "localhost"),
            port=int(env.get("DB_PORT", 3306)),
            user=env.get("DB_USER", "root"),
            password=env.get("DB_PASSWORD", ""),
            database=env.get("DB_NAME", "cesium_platform"),
            charset="utf8mb4",
        )
    except Exception as exc:  # noqa: BLE001 - CLI 入口需要给出可读错误
        print(f"[ERR] 数据库连接失败：{exc}")
        return 1

    try:
        with conn.cursor() as cursor:
            if table_exists(cursor, "岩体参数参考"):
                count = seed_legacy(cursor)
                conn.commit()
                print(f"[OK] 旧库 `岩体参数参考` 已写入/更新 {count} 条阿舍勒岩性参数")
            elif table_exists(cursor, "rock_params"):
                count = seed_new(cursor)
                conn.commit()
                print(f"[OK] 新库 `rock_params` 已写入/更新 {count} 条阿舍勒岩性参数")
            else:
                print("[ERR] 未找到 `岩体参数参考` 或 `rock_params`，请先执行爆破模块初始化")
                return 1

            # 回读校验
            if table_exists(cursor, "岩体参数参考"):
                cursor.execute(
                    "SELECT `岩体类型`, `密度_kgm3`, `弹性模量_GPa`, `抗压强度_MPa`, "
                    "`P波波速_ms`, `泊松比` FROM `岩体参数参考` "
                    "WHERE `岩体类型` LIKE '阿舍勒%' ORDER BY `岩体类型`"
                )
            else:
                cursor.execute(
                    "SELECT `rock_type`, `density`, `youngs_modulus`, `compressive_strength`, "
                    "`p_wave_speed`, `poisson_ratio` FROM `rock_params` "
                    "WHERE `rock_type` LIKE 'ashele%' ORDER BY `rock_type`"
                )
            for row in cursor.fetchall():
                print("  ", row)
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())

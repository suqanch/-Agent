AUTO_WEEKLY2_ACCOUNT_ID = "8aa9ae929ed5c056019ef8c602a60653"
AUTO_WEEKLY2_START_DATE = "2026-11-02"
AUTO_WEEKLY2_END_DATE = "2026-11-08"
AUTO_WEEKLY2_TAG_ASR_SAMPLES = 5

# 以下只影响离线材料整理；修改后重跑prepare，无需重新取数。
# 03和05每个专题的10通上限在prepare中固定。
# 每通ASR正文的字符上限；按时间顺序保留完整片段，不截断片段中的一句话。
AUTO_WEEKLY2_ASR_MAX_CHARS = 1500

# online平台可直连测试数据库，不建立SSH隧道。
# 同名环境变量可在运行时覆盖以下Skill默认值。
MYSQL_REMOTE_HOST = "10.41.81.170"
MYSQL_REMOTE_PORT = "3306"
MYSQL_HOST = MYSQL_REMOTE_HOST
MYSQL_PORT = MYSQL_REMOTE_PORT
MYSQL_DATABASE = "cop_aisalesassist"
MYSQL_USER = "root"
MYSQL_PASSWORD = ""
MYSQL_SSL = "false"

# 保留平台测试环境连接信息；online collect直连MySQL，不使用这些SSH字段。
SSH_HOST = "10.41.14.89"
SSH_PORT = "22088"
SSH_USER = "cop_hadoop"

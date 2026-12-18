"""Result-format boundary for records from before the 1.02 update."""

LEGACY_NO_RELIC_STATUS = '旧版结果未记录遗物'
LEGACY_RESULT_CUTOFF = 8


def is_legacy_result(record):
    version = (record.get('legacyFormat') or {}).get('resultVersion')
    return (
        isinstance(version, int) and version < LEGACY_RESULT_CUTOFF
    ) or record.get('relicStatus') == LEGACY_NO_RELIC_STATUS

"""Reglas candidatas del layout observado; sin deducirlas de la duración del stream."""
import struct

ROUND_TIME_OFFSET = 236
ROUNDS_TO_WIN_OFFSET = 253
ROUND_DATA_OFFSET = 7464
ROUND_HEADER_SIZE = 352
LAYOUT_MAGIC = struct.pack('<5I', 0x80000ec8, 1824, 352, 3808, 5632)


def extract_match_rules(block: bytes) -> dict:
    result = dict(roundTimeFrames=None, roundTimeSeconds=None, roundsToWin=None,
                  recordedRounds=None, status="unknown", layout="observed-rules-v1")
    if (len(block) < ROUND_DATA_OFFSET or block[8:28] != LAYOUT_MAGIC
            or struct.unpack_from('<I', block)[0] + 8 != len(block)):
        return result
    offset = ROUND_DATA_OFFSET
    scores = [0, 0]
    count = 0
    coherent_score = True
    while offset < len(block):
        if offset + ROUND_HEADER_SIZE > len(block):
            return result
        number, _, first_score, second_score = block[offset:offset+4]
        length1, length2 = struct.unpack_from('<2I', block, offset + 4)
        frames = struct.unpack_from('<I', block, offset + 24)[0]
        if (number != count + 1 or not 1 <= frames <= 100000
                or not length1 or not length2 or length1 % 32 or length2 % 32
                or offset + ROUND_HEADER_SIZE + length1 + length2 > len(block)):
            return result
        winner = block[offset + 32]
        if winner not in (0, 1) or [first_score, second_score] != scores or max(scores) >= 3:
            coherent_score = False
        if winner in (0, 1):
            scores[winner] += 1
        count += 1
        offset += ROUND_HEADER_SIZE + length1 + length2
    if not count:
        return result
    result['recordedRounds'] = count
    frames = struct.unpack_from('<I', block, ROUND_TIME_OFFSET)[0]
    target = block[ROUNDS_TO_WIN_OFFSET]
    # Solo se publica la pareja observada en el corpus: otras codificaciones,
    # incluida una posible opción infinita, requieren muestras controladas.
    if frames == 2700 and target == 3 and coherent_score and max(scores) == target:
        result.update(roundTimeFrames=frames, roundTimeSeconds=frames // 60,
                      roundsToWin=target, status="provisional")
    return result


def matches_rules(manifest: dict, *, round_time=None, rounds_to_win=None,
                  recorded_rounds=None) -> bool:
    """None no filtra; 'unknown' selecciona los valores sin identificar."""
    rules = manifest.get('matchRules') or {}
    for key, selected in [('roundTimeSeconds', round_time), ('roundsToWin', rounds_to_win),
                          ('recordedRounds', recorded_rounds)]:
        if selected is None:
            continue
        value = rules.get(key)
        if selected == 'unknown':
            if value is not None:
                return False
        elif type(value) is not int or value != selected:
            return False
    return True

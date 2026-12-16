"""Offline byte-mode QR codes for private pairing links (error correction M).

Use a compact v5 for IPv4, v8 for most DNS names, and v14 for long names.
A browser image and terminal output always use the same symbol.
"""

from base64 import b64encode
from itertools import chain, groupby, product, zip_longest

# Version, alignment centers, data bytes per RS block, parity bytes per block,
# remainder bits. All are fixed properties of QR Model 2, level M.
_FORMATS = (
    (5, (6, 30), (43, 43), 24, 7),
    (8, (6, 24, 42), (38, 38, 39, 39), 22, 0),
    (14, (6, 26, 46, 66), (40,) * 4 + (41,) * 5, 24, 3),
)


def _multiply(a: int, b: int) -> int:
    """Multiply in the QR code's GF(256), modulo x⁸ + x⁴ + x³ + x² + 1."""
    result = 0
    while b:
        if b & 1:
            result ^= a
        b >>= 1
        a <<= 1
        if a >= 256:
            a ^= 0x11D
    return result


def _parity(block: bytes, ecc: int) -> bytes:
    # Build the monic polynomial with roots 2⁰ through 2⁽ᵉᶜᶜ⁻¹⁾.
    generator = [1]
    root = 1
    for _ in range(ecc):
        terms = [_multiply(c, root) for c in generator]
        generator = [a ^ b for a, b in zip(generator + [0], [0] + terms)]
        root = _multiply(root, 2)

    work = bytearray(block) + bytearray(ecc)
    for i in range(len(block)):
        coefficient = work[i]
        for j, c in enumerate(generator):
            work[i + j] ^= _multiply(coefficient, c)
    return bytes(work[-ecc:])


def _bits(payload, version, sizes, ecc, remainder):
    length_width = 8 if version < 10 else 16
    header = f"0100{len(payload):0{length_width}b}"
    bits = header + "".join(f"{byte:08b}" for byte in payload) + "0000"
    data = int(bits, 2).to_bytes(len(bits) // 8, "big")
    data += (b"\xec\x11" * sum(sizes))[:sum(sizes) - len(data)]
    parts = []
    offset = 0
    for size in sizes:
        parts.append(data[offset:offset + size])
        offset += size
    interleaved = chain(zip_longest(*parts), zip(*(_parity(part, ecc) for part in parts)))
    return "".join(f"{byte:08b}" for byte in chain.from_iterable(interleaved)
                   if byte is not None) + "0" * remainder


# Each predicate selects the data modules to invert. Arguments are (row, column).
_MASKS = (
    lambda r, c: (r + c) % 2 == 0,
    lambda r, c: r % 2 == 0,
    lambda r, c: c % 3 == 0,
    lambda r, c: (r + c) % 3 == 0,
    lambda r, c: (r // 2 + c // 3) % 2 == 0,
    lambda r, c: r * c % 2 + r * c % 3 == 0,
    lambda r, c: (r * c % 2 + r * c % 3) % 2 == 0,
    lambda r, c: ((r + c) % 2 + r * c % 3) % 2 == 0,
)


def _symbol(bits: str, mask: int, version: int, centers) -> list[list[int]]:
    n = 17 + version * 4
    grid = [[-1] * n for _ in range(n)]  # -1 marks an unreserved data cell.
    for i in range(n):
        grid[i][6] = grid[6][i] = 1 - i % 2

    # Finder patterns including their separators, then the alignment target.
    for y, x in ((3, 3), (3, n - 4), (n - 4, 3)):
        for r in range(max(0, y - 4), min(n, y + 5)):
            for c in range(max(0, x - 4), min(n, x + 5)):
                grid[r][c] = int(max(abs(y - r), abs(x - c)) not in (2, 4))
    for y, x in product(centers, repeat=2):
        if (y, x) in ((6, 6), (6, n - 7), (n - 7, 6)):
            continue
        for r in range(y - 2, y + 3):
            for c in range(x - 2, x + 3):
                grid[r][c] = int(max(abs(y - r), abs(x - c)) != 1)

    if version >= 7:
        # Version information appears in the two remaining 3×6 regions.
        check = version << 12
        for shift in reversed(range(6)):
            if check & (1 << (12 + shift)):
                check ^= 0x1F25 << shift
        code = (version << 12) | check
        for i in range(18):
            x, y = n - 11 + i % 3, i // 3
            grid[y][x] = grid[x][y] = (code >> i) & 1

    # Both copies of the BCH-protected format word. Level M has prefix 00.
    remainder = mask << 10
    for i in (2, 1, 0):
        if remainder & (1 << (10 + i)):
            remainder ^= 0x537 << i
    word = ((mask << 10) | remainder) ^ 0x5412
    for i in range(15):
        bit = (word >> i) & 1
        if i < 8:
            grid[i + (i >= 6)][8] = grid[8][n - 1 - i] = bit
        else:
            grid[8][14 - i + (i == 8)] = grid[n - 15 + i][8] = bit
    grid[n - 8][8] = 1

    # Fill two columns per pass, skipping timing column 6.
    stream = iter(bits)
    invert = _MASKS[mask]
    rows = range(n - 1, -1, -1)
    for right in chain(range(n - 1, 6, -2), (5, 3, 1)):
        for r in rows:
            for c in (right, right - 1):
                if grid[r][c] == -1:
                    grid[r][c] = int(next(stream)) ^ invert(r, c)
        rows = rows[::-1]
    return grid


def _penalty(grid: list[list[int]]) -> int:
    """Prefer balanced symbols without large blocks, stripes or false finders."""
    area = len(grid) ** 2
    dark = sum(map(sum, grid))
    score = 10 * (abs(20 * dark - 10 * area) // area)
    for line in chain(grid, zip(*grid)):
        for _, run in groupby(line):
            length = len(list(run))
            if length >= 5:
                score += length - 2
        pattern = "".join(map(str, line))
        score += 40 * (pattern.count("10111010000") + pattern.count("00001011101"))
    for top, bottom in zip(grid, grid[1:]):
        for c in range(1, len(grid)):
            if top[c - 1] == top[c] == bottom[c - 1] == bottom[c]:
                score += 3
    return score


def _matrix(url, columns):
    payload = url.encode("ascii")
    for version, centers, sizes, ecc, remainder in _FORMATS:
        limit = sum(sizes) - (2 if version < 10 else 3)
        if len(payload) <= limit:
            break
    else:
        raise ValueError("QR pairing URL exceeds 362 bytes")
    if columns < 25 + version * 4:
        if columns == 45:
            raise ValueError("Compact QR pairing URL exceeds 84 bytes")
        raise ValueError("Insufficient terminal width for the pairing code")
    bits = _bits(payload, version, sizes, ecc, remainder)
    return min((_symbol(bits, mask, version, centers) for mask in range(8)), key=_penalty)


def svg_uri(url: str) -> str:
    """Only emit geometric paths, with no URL text or external references."""
    grid = _matrix(url, 81)
    size = len(grid) + 8
    path = "".join(f"M{x + 4} {y + 4}h1v1h-1z"
                   for y, row in enumerate(grid) for x, dark in enumerate(row) if dark)
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" '
           f'shape-rendering="crispEdges"><rect width="{size}" height="{size}" '
           f'fill="white"/><path d="{path}"/></svg>')
    return "data:image/svg+xml;base64," + b64encode(svg.encode("ascii")).decode("ascii")


def render(url: str, *, ansi: bool = True, columns: int = 45) -> str:
    """Return a compact QR code. Plain text assumes a dark terminal."""
    grid = _matrix(url, columns)
    blank = [0] * (len(grid) + 8)
    padded = [blank] * 4 + [[0] * 4 + row + [0] * 4 for row in grid] + [blank] * 5
    lines = []
    for top, bottom in zip(padded[::2], padded[1::2]):
        # White foreground, black background. A set bit is a dark module.
        line = "".join("█▀▄ "[2 * a + b] for a, b in zip(top, bottom))
        lines.append(f"\033[97;40m{line}\033[0m" if ansi else line)
    return "\n".join(lines)

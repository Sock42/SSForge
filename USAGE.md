# SlopForge Usage

## Basic command

```bash
python slopforge.py -i <input_file> -s <min_area> -o <output_file> [--scale <factor>]
```

## Parameters

| Flag | Description |
|------|-------------|
| `-i, --input` | Path to your OBJ or STL file |
| `-s, --size` | Minimum triangle area — controls detail level |
| `-o, --output` | Output filename (saved to `output/` folder) |
| `--scale` | Overall size multiplier (default: 1.0) |

## `-s` detail level guide

| Value | Result | When to use |
|-------|--------|-------------|
| `0.01` | Very detailed | Small, intricate models |
| `0.05` | Detailed | Standard models |
| `0.1` | Balanced | Good starting point for most models |
| `0.2` | Simplified | Large models where part count matters |
| `0.5` | Rough | Huge models, prioritizing performance |

Start at `0.1` and adjust from there.

## `--scale` guide

| Value | Result | When to use |
|-------|--------|-------------|
| `0.5` | Half size | Small fighters, drones |
| `1.0` | Original | Default |
| `2.0` | Double | Capital ships |
| `5.0` | 5x | Massive structures |

## Examples

```bash
# Simple ship
python slopforge.py -i ship.obj -s 0.1 -o my_ship.craft

# Detailed tank at 2x scale
python slopforge.py -i tank.obj -s 0.05 --scale 2.0 -o big_tank.craft

# Small fighter at half scale
python slopforge.py -i fighter.obj -s 0.2 --scale 0.5 -o fighter.craft

# Large carrier with fewer parts
python slopforge.py -i carrier.obj -s 0.3 --scale 5.0 -o carrier.craft
```

## Output

Craft files go to the `output/` directory. Drop them in your KSP save's `Ships/SPH/` folder and load from the SPH.

Requires BD Armory to be installed in KSP.

## Help

```bash
python slopforge.py --help
```

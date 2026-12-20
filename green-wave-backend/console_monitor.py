import time
from typing import Dict
from models import Junction, SignalState

# ANSI Terminal Colors
RESET = "\033[0m"
BOLD = "\033[1m"
RED = "\033[91m"
GREEN = "\033[92m"
YELLOW = "\033[93m"
CYAN = "\033[96m"
MAGENTA = "\033[95m"
DIM = "\033[2m"

def log_event(category: str, title: str, details: Dict[str, object], color: str = CYAN):
    ts = time.strftime("%H:%M:%S")
    print(f"\n{color}{BOLD}┏━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┓{RESET}")
    print(f"{color}{BOLD}┃ [{ts}] {category:<18} │ {title:<38} ┃{RESET}")
    print(f"{color}{BOLD}┣━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┫{RESET}")
    for k, v in details.items():
        print(f"{color}┃{RESET} {BOLD}{k:<22}:{RESET} {str(v):<43} {color}┃{RESET}")
    print(f"{color}{BOLD}┗━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┛{RESET}")

def print_junction_board(junctions: Dict[str, Junction]):
    print(f"\n{BOLD}--- LIVE CORRIDOR SIGNAL MATRIX ---{RESET}")
    print(f"{'ID':<8} {'JUNCTION NAME':<32} {'STATE':<12} {'GREEN LANE':<12} {'TIMER / BONUS'}")
    print("-" * 82)
    for j in junctions.values():
        if j.state == SignalState.FLUSH:
            state_str = f"{GREEN}{BOLD}FLUSH (GREEN){RESET}"
            timer_str = f"{j.flush_duration_sec}s flush"
        elif j.state == SignalState.RECOVERY:
            rem = max(0, int((j.recovery_ends_at or 0) - time.time()))
            state_str = f"{YELLOW}{BOLD}RECOVERY     {RESET}"
            timer_str = f"+{j.perpendicular_bonus_sec}s cross ({rem}s left)"
        else:
            state_str = f"{DIM}NORMAL       {RESET}"
            timer_str = "Standard cycle"

        vec = j.active_green_vector.value if j.active_green_vector else "AUTO"
        print(f"{j.id:<8} {j.name:<32} {state_str}   {vec:<12} {timer_str}")
    print("-" * 82 + "\n")
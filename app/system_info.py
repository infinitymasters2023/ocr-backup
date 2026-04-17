import platform
import psutil
import socket
import uuid
import subprocess
import time
import os
from datetime import datetime


def get_size(bytes, suffix="B"):
    factor = 1024
    for unit in ["", "K", "M", "G", "T", "P"]:
        if bytes < factor:
            return f"{bytes:.2f} {unit}{suffix}"
        bytes /= factor


def get_os_info():
    print("\n" + "="*50)
    print("         OPERATING SYSTEM INFO")
    print("="*50)
    uname = platform.uname()
    print(f"  OS                : {uname.system}")
    print(f"  OS Version        : {uname.version}")
    print(f"  OS Release        : {uname.release}")
    print(f"  Node Name         : {uname.node}")
    print(f"  Python Version    : {platform.python_version()}")
    print(f"  Boot Time         : {datetime.fromtimestamp(psutil.boot_time()).strftime('%Y-%m-%d %H:%M:%S')}")


def get_cpu_info():
    print("\n" + "="*50)
    print("         CPU INFORMATION")
    print("="*50)
    print(f"  Processor         : {platform.processor()}")
    print(f"  Architecture      : {platform.machine()}")
    print(f"  Physical Cores    : {psutil.cpu_count(logical=False)}")
    print(f"  Logical Cores     : {psutil.cpu_count(logical=True)}")
    cpu_freq = psutil.cpu_freq()
    if cpu_freq:
        print(f"  Max Frequency     : {cpu_freq.max:.2f} MHz")
        print(f"  Min Frequency     : {cpu_freq.min:.2f} MHz")
        print(f"  Current Frequency : {cpu_freq.current:.2f} MHz")
    print(f"  CPU Usage         : {psutil.cpu_percent(interval=1)}%")
    for i, pct in enumerate(psutil.cpu_percent(percpu=True, interval=1)):
        print(f"    Core {i+1}          : {pct}%")


def get_memory_info():
    print("\n" + "="*50)
    print("         MEMORY INFORMATION")
    print("="*50)
    vm = psutil.virtual_memory()
    print(f"  Total RAM         : {get_size(vm.total)}")
    print(f"  Available         : {get_size(vm.available)}")
    print(f"  Used              : {get_size(vm.used)}")
    print(f"  Percentage Used   : {vm.percent}%")
    swap = psutil.swap_memory()
    print(f"\n  Swap Total        : {get_size(swap.total)}")
    print(f"  Swap Used         : {get_size(swap.used)}")
    print(f"  Swap Free         : {get_size(swap.free)}")
    print(f"  Swap Usage        : {swap.percent}%")


def get_disk_info():
    print("\n" + "="*50)
    print("         DISK INFORMATION")
    print("="*50)
    for partition in psutil.disk_partitions():
        print(f"\n  Device            : {partition.device}")
        print(f"  Mount Point       : {partition.mountpoint}")
        print(f"  File System       : {partition.fstype}")
        try:
            usage = psutil.disk_usage(partition.mountpoint)
            print(f"  Total Size        : {get_size(usage.total)}")
            print(f"  Used              : {get_size(usage.used)}")
            print(f"  Free              : {get_size(usage.free)}")
            print(f"  Usage             : {usage.percent}%")
        except PermissionError:
            print("  [Permission Denied]")
    disk_io = psutil.disk_io_counters()
    if disk_io:
        print(f"\n  Total Read        : {get_size(disk_io.read_bytes)}")
        print(f"  Total Write       : {get_size(disk_io.write_bytes)}")


def get_network_info():
    print("\n" + "="*50)
    print("         NETWORK INFORMATION")
    print("="*50)
    print(f"  Hostname          : {socket.gethostname()}")
    try:
        print(f"  IP Address        : {socket.gethostbyname(socket.gethostname())}")
    except Exception:
        print(f"  IP Address        : Unavailable")
    print(f"  MAC Address       : {':'.join(['{:02x}'.format((uuid.getnode() >> i) & 0xff) for i in range(0, 8*6, 8)][::-1])}")
    net_io = psutil.net_io_counters()
    print(f"  Bytes Sent        : {get_size(net_io.bytes_sent)}")
    print(f"  Bytes Received    : {get_size(net_io.bytes_recv)}")
    print(f"\n  Network Interfaces:")
    for iface, addrs in psutil.net_if_addrs().items():
        print(f"\n    Interface       : {iface}")
        for addr in addrs:
            if addr.family == socket.AF_INET:
                print(f"      IPv4          : {addr.address}")
                print(f"      Netmask       : {addr.netmask}")
            elif addr.family == socket.AF_INET6:
                print(f"      IPv6          : {addr.address}")


def get_battery_info():
    battery = psutil.sensors_battery()
    if battery:
        print("\n" + "="*50)
        print("         BATTERY INFORMATION")
        print("="*50)
        print(f"  Battery Level     : {battery.percent:.1f}%")
        print(f"  Power Plugged In  : {'Yes' if battery.power_plugged else 'No'}")
        if battery.secsleft != psutil.POWER_TIME_UNLIMITED and not battery.power_plugged:
            mins, secs = divmod(battery.secsleft, 60)
            hrs, mins  = divmod(mins, 60)
            print(f"  Time Remaining    : {hrs}h {mins}m")


def get_temperature_info():
    try:
        temps = psutil.sensors_temperatures()
        if temps:
            print("\n" + "="*50)
            print("         TEMPERATURE SENSORS")
            print("="*50)
            for name, entries in temps.items():
                for entry in entries:
                    print(f"  {name} ({entry.label or 'N/A'}) : {entry.current}°C")
    except AttributeError:
        pass


def get_internet_speed():
    """
    Uses speedtest-cli (Speedtest.net) for accurate internet speed.
    Install: pip install speedtest-cli
    """
    print("\n" + "="*50)
    print("         INTERNET SPEED TEST")
    print("="*50)

    def rate_speed(mbps):
        if mbps is None:  return "Unavailable"
        if mbps >= 100:   return "Excellent  🟢"
        if mbps >= 50:    return "Good       🟢"
        if mbps >= 20:    return "Average    🟡"
        if mbps >= 5:     return "Poor       🔴"
        return                   "Very Poor  🔴"

    def rate_latency(ms):
        if ms is None:    return "Unavailable"
        if ms < 10:       return "Excellent  🟢"
        if ms < 30:       return "Good       🟢"
        if ms < 60:       return "Average    🟡"
        if ms < 100:      return "Poor       🔴"
        return                   "Very Poor  🔴"

    def speed_tip(mbps):
        if mbps is None:  return "No connection detected."
        if mbps >= 100:   return "Ultra-fast — perfect for 4K/8K streaming, gaming & large uploads."
        if mbps >= 50:    return "Very fast — great for HD streaming, video calls & remote work."
        if mbps >= 20:    return "Good — handles HD streaming and most daily tasks."
        if mbps >= 5:     return "Average — SD streaming ok; may lag on HD/video calls."
        if mbps >= 1:     return "Slow — basic browsing works but expect delays."
        return                   "Very slow — check your router or contact your ISP."

    try:
        import speedtest as st_lib
    except ImportError:
        print("  ⚠  speedtest-cli not installed.")
        print("     Run: pip install speedtest-cli")
        return

    try:
        st = st_lib.Speedtest(secure=True)

        print("  [1/3] Finding best server...", end=" ", flush=True)
        best = st.get_best_server()
        print(f"✔  {best['sponsor']} ({best['name']}, {best['country']}) — {round(best['latency'],1)} ms")

        print("  [2/3] Testing download speed...", end=" ", flush=True)
        st.download(threads=4)
        print("✔")

        print("  [3/3] Testing upload speed...", end=" ", flush=True)
        st.upload(threads=4, pre_allocate=False)
        print("✔\n")

        r      = st.results.dict()
        dl     = round(r["download"] / 1_000_000, 2)
        ul     = round(r["upload"]   / 1_000_000, 2)
        png    = round(r["ping"], 2)
        srv    = r.get("server", {})
        cli    = r.get("client", {})
        jitter = round(srv.get("latency", 0), 2)

        print(f"  Download Speed    : {dl:<10} Mbps  [{rate_speed(dl)}]")
        print(f"  Upload Speed      : {ul:<10} Mbps  [{rate_speed(ul)}]")
        print(f"  Ping (Latency)    : {png:<10} ms    [{rate_latency(png)}]")
        print(f"  Jitter            : {jitter} ms")

        print(f"\n  ── Server Info ──────────────────────────────────────")
        print(f"  Sponsor           : {srv.get('sponsor')}")
        print(f"  Location          : {srv.get('name')}, {srv.get('country')}")
        print(f"  Host              : {srv.get('host')}")
        print(f"  Distance          : {round(srv.get('d', 0), 1)} km")

        print(f"\n  ── Your Connection ──────────────────────────────────")
        print(f"  ISP               : {cli.get('isp')}")
        print(f"  Public IP         : {cli.get('ip')}")
        print(f"  Country           : {cli.get('country')}")

        overall = rate_speed(dl)
        print(f"\n  ★ Overall Rating  : {overall}")
        print(f"  → {speed_tip(dl)}")

        try:
            st.results.share()
            share = r.get("share")
            if share:
                print(f"\n  📊 Speedtest Result : {share}")
        except Exception:
            pass

    except Exception as e:
        print(f"  ⚠  Speed test failed: {e}")
        print("     Make sure speedtest-cli is installed: pip install speedtest-cli")


def main():
    print("\n" + "*"*50)
    print("     FULL SYSTEM CONFIGURATION REPORT")
    print(f"     Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("*"*50)

    get_os_info()
    get_cpu_info()
    get_memory_info()
    get_disk_info()
    get_network_info()
    get_battery_info()
    get_temperature_info()
    get_internet_speed()

    print("\n" + "="*50)
    print("         END OF REPORT")
    print("="*50 + "\n")


if __name__ == "__main__":
    try:
        import psutil
    except ImportError:
        print("Installing psutil...")
        subprocess.check_call(["pip", "install", "psutil", "-q"])
        import psutil
    main()

import sys

from ph import config, system


def main():
    args = sys.argv[1:]
    config.setup_logging()
    if "--register-task" in args:
        system.register_task(sys.executable)
        return
    if "--unregister-task" in args:
        system.unregister_task()
        return
    if system.instance_exists():
        system.message("Printer Helper is already running.\nLook for the printer icon in the system tray.")
        return
    if config.FROZEN and not system.is_admin() and "--from-task" not in args and "--elevated" not in args:
        # Start through the startup task (runs with highest privileges, no UAC prompt).
        if system.run_task() and system.wait_instance(10):
            return
        if system.relaunch_elevated():
            return
        config.log.warning("Running without admin rights - driver installs may fail.")
    handle = system.acquire_instance()
    if not handle:
        return
    from ph.app import App
    try:
        App().start()
    except Exception as e:
        config.log.exception("Fatal error")
        system.message(f"Printer Helper stopped because of an error:\n{e}\n\nLog: {config.LOG_FILE}")


if __name__ == "__main__":
    main()

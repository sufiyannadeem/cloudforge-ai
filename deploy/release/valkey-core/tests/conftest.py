def pytest_configure(config):
    config.addinivalue_line('markers','workstation: needs locally retained evidence (never part of the hosted mandatory run; hosted run is -m "not workstation" with zero skips)')

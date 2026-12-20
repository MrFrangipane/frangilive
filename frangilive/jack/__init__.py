"""
Infrastructure shared by the JACK adapters (audio matrix, MIDI clock): native binary paths, the line-protocol
process and the port wiring worker. Not a bounded context: no domain, used only by `*/infrastructure/jack_*`.
"""

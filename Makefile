.PHONY: install demo test dashboard deliverability learn
install:        ; pip install -r requirements.txt
demo:           ; python -m signal_engine.cli demo
test:           ; python -m pytest -q
dashboard:      ; python -m signal_engine.cli dashboard
deliverability: ; python -m signal_engine.cli deliverability
learn:          ; python -m signal_engine.cli learn

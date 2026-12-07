# BPG400 Vacuum Dashboard

A dark Plotly dashboard for live BPG400 pressure readings in Torr. Use Python
3.9 or newer.

```bash
python3 -m pip install -r requirements.txt
python3 dashboard.py --port /dev/cu.usbserial-A7022UKB
```

The port can also be supplied with `BPG400_PORT`. Open
<http://127.0.0.1:8050> in a browser; use `--host` or `--web-port` to change
the web server address. The chart keeps the most recent 600 samples (about ten
minutes at the one-second polling interval).

Select **RECORD** to create a timestamped `.xlsx` file in `recordings/`, then
select **STOP** to finish recording. The spreadsheet contains local timestamps
and pressure values in Torr.

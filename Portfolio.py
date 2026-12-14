import streamlit as st
import pandas as pd
import numpy as np
import yfinance as yf
import altair as alt
import matplotlib.pyplot as plt
import io
import base64
from collections import deque
from datetime import datetime, timedelta

st.set_page_config(page_title="Brokkoli Portfolio-Monitor", layout="wide")

# --- 1. PASSWORTSCHUTZ ---
def check_password():
    if "authenticated" not in st.session_state:
        st.session_state.authenticated = False
    if st.session_state.authenticated:
        return True

    st.title("🔒 Privater Portfolio-Bereich")
    pwd = st.text_input("Passwort eingeben:", type="password")
    if st.button("Anmelden"):
        if pwd == st.secrets["PORTFOLIO_PASSWORD"]:
            st.session_state.authenticated = True
            st.rerun()
        else:
            st.error("Falsches Passwort.")
    return False

if not check_password():
    st.stop()

# --- 2. DATEN AUS GOOGLE SHEETS LADEN (OHNE API) ---
@st.cache_data(ttl=300)
def load_transactions():
    url = st.secrets["SHEET_CSV_URL"]
    df = pd.read_csv(url)
    df.columns = df.columns.str.strip()

    def clean_number(val):
        if pd.isna(val):
            return 0.0
        if isinstance(val, (int, float)):
            return float(val)
        val_str = str(val).strip()
        if val_str in ["-", "", "nan", "None"]:
            return 0.0
        val_str = val_str.replace(".", "").replace(",", ".")
        try:
            return float(val_str)
        except ValueError:
            return 0.0

    df["Stückzahl_num"] = df["Stückzahl"].apply(clean_number) if "Stückzahl" in df.columns else 0.0
    df["Kurs_num"] = df["Kurs"].apply(clean_number) if "Kurs" in df.columns else 0.0
    df["Gesamtwert_num"] = df["Gesamtwert"].apply(clean_number) if "Gesamtwert" in df.columns else 0.0
    if "ISIN" in df.columns:
        df["ISIN"] = df["ISIN"].astype(str).str.strip()
    if "Datum" in df.columns:
        # Sauberes Parsing ohne Tag/Monat-Verdreher bei YYYY-MM-DD
        s_dt = df["Datum"].astype(str).str.strip()
        parsed_iso = pd.to_datetime(s_dt, format="%Y-%m-%d", errors="coerce")
        parsed_de = pd.to_datetime(s_dt, format="%d.%m.%Y", errors="coerce")
        df["Datum"] = parsed_iso.fillna(parsed_de)
    return df

# Vollständiges ISIN-zu-Ticker-Mapping
ISIN_TO_TICKER = {
    "CA05156X8504": "ACB",        # Aurora Cannabis
    "DE0005313704": "AFX.DE",     # Carl Zeiss Meditec
    "DE0006452907": "NEM.DE",     # Nemetschek
    "DE0007164600": "SAP.DE",     # SAP SE
    "DE000A0D9PT0": "MTX.DE",     # MTU Aero Engines
    "DE000A2YN900": "TMV.DE",     # TeamViewer
    "DK0062498333": "NOV.DE",     # Novo-Nordisk B
    "FR0000120321": "OR.PA",      # L'Oreal
    "KYG694511059": "PAX",        # Patria Investments
    "KYG875721634": "0700.HK",    # Tencent Holdings
    "NL0000235190": "AIR.DE",     # Airbus
    "NL0000395903": "WKL.AS",     # Wolters Kluwer
    "NO0012470089": "TOM.OL",     # Tomra Systems
    "US00130H1059": "AES",        # AES Corp
    "US0080731088": "AVAV",       # AeroVironment
    "US0091581068": "APD",        # Air Products & Chemicals
    "US02079K1079": "GOOG",       # Alphabet C
    "US0231351067": "AMZN",       # Amazon.com
    "US0394831020": "ADM",        # Archer-Daniels-Midland
    "US1101221083": "BMY",        # Bristol-Myers Squibb
    "US1405011073": "CSWC",       # Capital Southwest
    "US18467V1098": "YOU",        # Clear Secure
    "US26853E1029": "EH",         # EHang Holdings
    "US3131483063": "AGM",        # Federal Agricultural Mortgage
    "US3703341046": "GIS",        # General Mills
    "US4523271090": "ILMN",       # Illumina
    "US4581401001": "INTC",       # Intel
    "US46625H1005": "JPM",        # JPMorgan Chase
    "US47759T1007": "JKS",        # JinkoSolar ADR
    "US4943681035": "KMB",        # Kimberly-Clark
    "US5738741041": "MRVL",       # Marvell Technology
    "US59522J1034": "MAA",        # Mid-America Apartment Communities
    "US6153691059": "MCO",        # Moody's
    "US6974351057": "PANW",       # Palo Alto Networks
    "US7010941042": "PH",         # Parker-Hannifin
    "US7427181091": "PG",         # Procter & Gamble
    "US81762P1021": "NOW",        # ServiceNow
    "US8288061091": "SPG",        # Simon Property Group
    "US8326964058": "SJM",        # J.M. Smucker
    "US84624L1061": "A42D4F.SG",  # Space Exploration Technologies A
    "US8807701029": "TER",        # Teradyne
    "US9043112062": "UA",         # Under Armour C
    "US9113121068": "UPS",        # United Parcel Service 'B'
    "US92345Y1064": "VRSK",       # Verisk Analytics
    "US92826C8394": "V",          # Visa
    "US92936U1097": "WPC",        # W.P. Carey
}

@st.cache_data(ttl=300)
def get_fx_rates():
    rates = {"EUR": 1.0}
    pairs = {"USD": "EURUSD=X", "NOK": "EURNOK=X", "HKD": "EURHKD=X", "CAD": "EURCAD=X"}
    for curr, symbol in pairs.items():
        try:
            hist = yf.Ticker(symbol).history(period="5d")
            if not hist.empty:
                rates[curr] = float(hist["Close"].iloc[-1])
        except Exception:
            pass
    return rates

def make_sparkline_data_uri(series_values, is_positive):
    """Erzeugt ein transparentes Mini-Linienchart (ohne Achsen/Text) in Grün oder Rot als Base64-PNG."""
    fig, ax = plt.subplots(figsize=(2.2, 0.55), dpi=100)
    fig.patch.set_alpha(0.0)
    ax.patch.set_alpha(0.0)

    color = "#00CC96" if is_positive else "#FF4B4B"
    if len(series_values) >= 2:
        ax.plot(range(len(series_values)), series_values, color=color, linewidth=2.0)
    else:
        ax.plot([0, 1], [1, 1], color=color, linewidth=2.0)

    ax.axis("off")
    plt.subplots_adjust(left=0.02, right=0.98, top=0.92, bottom=0.08)

    buf = io.BytesIO()
    plt.savefig(buf, format="png", transparent=True, dpi=100)
    plt.close(fig)
    b64 = base64.b64encode(buf.getvalue()).decode("utf-8")
    return f"data:image/png;base64,{b64}"

@st.cache_data(ttl=300)
def get_quote_snapshots(isins_tuple):
    """Lädt aktuellen Kurs, Vortagesschluss, 1-Jahres-Historie (in EUR) & Mini-Chart-Bild."""
    fx_rates = get_fx_rates()
    snapshots = {}
    target_1y = pd.Timestamp.today().normalize() - timedelta(days=365)

    for isin in isins_tuple:
        sym = ISIN_TO_TICKER.get(isin)
        if not sym:
            continue
        try:
            t = yf.Ticker(sym)
            hist = t.history(period="13mo")
            if hist.empty:
                continue

            hist = hist.dropna(subset=["Close"])
            hist.index = pd.to_datetime(hist.index).tz_localize(None).normalize()

            currency = t.fast_info.get("currency", "EUR")
            fx = fx_rates.get(currency, 1.0)
            if not fx or fx <= 0:
                fx = 1.0

            close_eur = hist["Close"] / fx
            cur_eur = float(close_eur.iloc[-1])
            prev_1d_eur = float(close_eur.iloc[-2]) if len(close_eur) >= 2 else cur_eur

            hist_1y_before = close_eur[close_eur.index <= target_1y]
            if not hist_1y_before.empty:
                prev_1y_eur = float(hist_1y_before.iloc[-1])
            else:
                prev_1y_eur = float(close_eur.iloc[0])

            series_1y = close_eur[close_eur.index >= target_1y]
            if series_1y.empty:
                series_1y = close_eur

            is_1y_pos = (cur_eur >= prev_1y_eur)
            spark_uri = make_sparkline_data_uri(series_1y.tolist(), is_1y_pos)

            snapshots[isin] = {
                "current": cur_eur,
                "prev_1d": prev_1d_eur,
                "prev_1y": prev_1y_eur,
                "series_1y": series_1y,
                "sparkline": spark_uri,
                "is_1y_pos": is_1y_pos,
            }
        except Exception:
            pass
    return snapshots

@st.cache_data(ttl=3600)
def build_history_series(df_input, current_prices_dict):
    """Berechnet die tägliche Entwicklung von Depotwert und Netto-Einzahlungen ab 2017."""
    df_all = df_input.dropna(subset=["Datum"]).copy()
    df_all = df_all.sort_values(by="Datum", kind="mergesort")

    end_dt = pd.Timestamp.today().normalize()
    start_dt = df_all["Datum"].min().normalize()
    all_dates = pd.date_range(start=start_dt, end=end_

from pathlib import Path
import pandas as pd

out = Path(__file__).parent / "saude_sintetico.csv"

df = pd.DataFrame(
    {
        "brinco": [4604, 4604, 4604, 4701, 4701],
        "data_mudanca_status": [
            "2025-01-01 00:00:00",
            "2025-01-03 08:00:00",
            "2025-01-05 10:00:00",
            "2025-01-02 12:00:00",
            "2025-01-04 18:00:00",
        ],
        "status_saude": ["Normal", "Desafio", "Observação", "Normal", "Grave"],
        "status_saude_anterior": [None, "Normal", "Desafio", None, "Normal"],
        "prox_status_saude": ["Desafio", "Observacao", None, "Grave", None],
    }
)

df.to_csv(out, index=False)
print(out)

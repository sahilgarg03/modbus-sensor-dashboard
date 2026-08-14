import pandas as pd
import matplotlib.pyplot as plt

df=pd.read_csv("logs/data.csv")
plt.figure(figsize=(10,4))
plt.plot(df["Temperature"],label="Temperature")
plt.plot(df["Humidity"],label="Humidity")
plt.legend()
plt.grid(True)
plt.show()

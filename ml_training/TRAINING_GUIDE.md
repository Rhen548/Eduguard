# Paano mag-train at makita ang accuracy sa bawat run

**Training lang muna. Walang integration.** OULAD ang fixed dataset. Hindi kailangang mag-install muli ng packages o baguhin ang main Django environment.

**Final evaluation completed:** basahin ang **final_model/REPORT.md** at **oulad_final_evaluation.ipynb**. Frozen na ang napiling research candidate. Ang commands sa ibaba ay available pa rin para sa bagong hiwalay na experiments, pero hindi na kailangang mag-ulit ng parehong run para lang taasan ang bilang ng training. Walang bagong run na automatic na papalit sa final package.

## 1. Buksan ang tamang terminal

Sa VS Code, pindutin **Terminal > New Terminal**. PowerShell ang gamitin. Kung ibang folder ang nakabukas, patakbuhin:

```powershell
Set-Location -LiteralPath "C:\wamp64\www\Eduguard"
```

## 2. Simulan ang training

```powershell
.\ml_training\.venv\Scripts\python.exe -B ml_training\train_oulad.py
```

Ito ay tunay na Jupyter execution: pinapatakbo ng command ang notebook gamit ang isolated Jupyter kernel. Default nitong ihambing ang Logistic Regression, Random Forest at HistGradientBoosting sa grouped training CV. Training-CV average precision ang pumipili ng model; separate validation F1 ang pumipili ng threshold.

Hintaying lumabas ang **TRAINING COMPLETED**. Ipapakita ang accuracy, balanced accuracy, precision, recall, F1, ROC AUC, average precision, false alerts at missed outcomes. May hiwalay na validation at reused-benchmark results, pati Dummy baseline.

## 3. Tingnan ulit ang latest results nang walang retraining

```powershell
.\ml_training\.venv\Scripts\python.exe -B ml_training\show_training_results.py
```

## 4. Ihambing ang lahat ng runs

```powershell
.\ml_training\.venv\Scripts\python.exe -B ml_training\show_training_results.py --history
```

Bawat run ay may unique ID at folder sa **ml_training/runs/**. Walang old run na pinapalitan. Makikita rin sa history kung may failed/interrupted run; hindi ito itatago bilang successful result. Ang metric partition ay nasa table para hindi mapaghalo ang validation at benchmark accuracy.

## 5. Tingnan ang outputs sa Jupyter/Excel

Sa Explorer:

1. **ml_training > runs > [run ID na ipinakita sa terminal]**.
2. Buksan ang **training.ipynb** para sa actual executed Jupyter cells, tables at charts.
3. Buksan ang **REPORT.md** para sa readable summary.
4. **metrics.csv** ang metrics table; **predictions.csv** ang actual-versus-predicted OULAD outcomes.
5. **results.json** ang complete results; **config.json** ang settings; **model.joblib** ang model ng run na iyon.

Ang lumang `output/training_results.json` ay Version 1 pa rin. Ang `output/tuning_v2/` ay preserved Version 2. Ang bagong command ay sumusulat sa **runs/**, hindi sa frozen prototype files.

## 6. Baguhin ang isang setting sa bagong experiment

Halimbawa: HistGradientBoosting na 300 boosting rounds:

```powershell
.\ml_training\.venv\Scripts\python.exe -B ml_training\train_oulad.py --model histgb --max-iter 300
```

Halimbawa: Random Forest na 300 trees:

```powershell
.\ml_training\.venv\Scripts\python.exe -B ml_training\train_oulad.py --model random-forest --trees 300
```

`--max-iter` ay para sa HistGradientBoosting. `--trees` ay para sa Random Forest. Mas maraming rounds/trees ay hindi garantiya ng mas magandang generalization o accuracy. Ihambing ang buong metrics, at panatilihin ang lahat ng results.

Bawat command ay **bagong fit mula sa parehong dataset**, hindi continuation ng dating model. Ang `--max-iter 300` ay 300 boosting rounds sa bagong run; hindi ito idinadagdag sa 150 rounds ng nakaraang run.

Para sa development-only run na hindi muling titingin sa benchmark:

```powershell
.\ml_training\.venv\Scripts\python.exe -B ml_training\train_oulad.py --model histgb --max-iter 300 --no-benchmark
```

Makikita pa rin ang accuracy, pero validation accuracy iyon; ginamit ang validation para sa threshold selection at hindi ito unbiased final test estimate. Huwag ihambing iyon nang direkta sa benchmark accuracy.

Para ma-reproduce ang isang run, gamitin ang actual `config.json` path na nasa run folder:

```powershell
.\ml_training\.venv\Scripts\python.exe -B ml_training\train_oulad.py --config "ml_training\runs\20261113_201902_995777_158b7c\config.json"
```

Ang halimbawa sa itaas ay actual first session run. Laging gagawa ng bagong run folder ang replay. Maaari ring mag-override ng setting pagkatapos ng `--config`.

## 7. Manual Jupyter training

1. Buksan ang **ml_training/oulad_train_session.ipynb**.
2. **Select Kernel > Python Environments > ml_training/.venv/Scripts/python.exe**.
3. Sa unang code cell, i-edit ang `MANUAL_CONFIG` kung kailangan.
4. Pindutin ang **Run All**, o **Shift+Enter** mula itaas pababa.
5. Automatic na saved ang model/reports sa bagong run folder. **Ctrl+S** para i-save ang displayed notebook outputs. Ang terminal runner ang automatic na gumagawa ng per-run executed `training.ipynb`.

## Paano basahin ang metrics

| Metric | Ibig sabihin |
| --- | --- |
| Accuracy | Bahagi ng lahat ng predictions na tama. |
| Precision | Sa mga na-flag, ilan ang actual Fail/Withdrawn. |
| Recall | Sa actual Fail/Withdrawn, ilan ang na-flag. |
| F1 | Pinagsamang sukatan ng precision at recall. |
| False alerts | Pass/Distinction na maling na-flag. |
| Missed outcomes | Fail/Withdrawn na hindi nakita. |

Parehong data at settings ay karaniwang parehong resulta. Hindi bagong kaalaman ang nadadagdag dahil lang inulit ang command. Fixed ang student split/seed para maiwasan ang pagpili ng lucky split. Ang 2014J benchmark ay nakita na sa prior experiments; repeated benchmark comparisons ay hindi bagong independent validation. Walang universal accuracy percentage na awtomatikong nagbibigay ng integration approval.

Submission-only ang default. May optional `--features score-assisted`, ngunit may assumption na available na ang grades sa cutoff dahil walang grade-publication timestamps ang OULAD. Ihiwalay ang interpretasyon nito sa primary submission-only runs.

"""Воспроизводимые расчёты к лекции 8 о проверке прогноза.

Запуск из корня репозитория:
    python machine_learning/examples/lecture08.py --out /tmp/lecture08

Все данные искусственные. Коэффициенты генератора не являются законами
наноэмульсий. Два внешних дня иллюстрируют проверку, но не дают точной
оценки переноса на новое сырьё, прибор или производственный процесс.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
import sklearn
from scipy.stats import norm
from sklearn.compose import ColumnTransformer
from sklearn.dummy import DummyRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.model_selection import GroupKFold, GridSearchCV, cross_val_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler


SEED = 111
FEATURES = ["oil", "squalene_pct", "sonication_min"]
ALPHAS = [0.1, 1, 10, 100]


def write_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def generate_data() -> tuple[pd.DataFrame, pd.DataFrame]:
    """12 дней × 4 партии × 3 технических отсчёта; одна строка модели на партию."""
    rng = np.random.default_rng(SEED)
    rows = []
    for campaign in range(12):
        day_shift = rng.normal(0, 4)
        for batch in range(4):
            oil = ["peach", "apricot"][(campaign + batch) % 2]
            squalene = float((campaign + 2 * batch) % 3)
            sonication = [5, 10, 15, 20][(campaign + batch) % 4]
            mean_d = (155 - 6 * squalene - 1.1 * sonication
                      + (7 if oil == "apricot" else 0) + day_shift
                      + rng.normal(0, 2))
            for repeat in range(3):
                rows.append((f"C{campaign:02d}-B{batch}", campaign, oil,
                             squalene, sonication, repeat,
                             mean_d + rng.normal(0, 2)))
    raw = pd.DataFrame(rows, columns=["batch_id", "campaign_id", "oil",
                                      "squalene_pct", "sonication_min",
                                      "repeat", "diameter_nm"])
    batches = (raw.groupby(["batch_id", "campaign_id", "oil",
                            "squalene_pct", "sonication_min"], as_index=False)
                 .agg(diameter_nm=("diameter_nm", "mean"),
                      sd_technical_nm=("diameter_nm", "std"),
                      n_technical=("diameter_nm", "size")))
    assert len(raw) == 144 and len(batches) == 48
    assert batches.batch_id.is_unique and batches.n_technical.eq(3).all()
    return raw, batches


def validate_model(batches: pd.DataFrame, out: Path) -> dict:
    """Внутренняя групповая CV на днях 0–9, внешний тест на днях 10–11."""
    train = batches.campaign_id < 10
    test = ~train
    assert set(batches.loc[train, "campaign_id"]).isdisjoint(
        batches.loc[test, "campaign_id"])
    X_train, X_test = batches.loc[train, FEATURES], batches.loc[test, FEATURES]
    y_train, y_test = batches.loc[train, "diameter_nm"], batches.loc[test, "diameter_nm"]
    groups = batches.loc[train, "campaign_id"]
    cv = GroupKFold(n_splits=5)
    splits = []
    for fold, (fit_idx, valid_idx) in enumerate(cv.split(X_train, y_train, groups), 1):
        fit_days, valid_days = set(groups.iloc[fit_idx]), set(groups.iloc[valid_idx])
        assert fit_days.isdisjoint(valid_days)
        for role, idx in (("fit", fit_idx), ("validation", valid_idx)):
            for row_idx in X_train.iloc[idx].index:
                row = batches.loc[row_idx]
                splits.append({"fold": fold, "role": role,
                               "campaign_id": int(row.campaign_id), "batch_id": row.batch_id})
    pd.DataFrame(splits).to_csv(out / "cv_split_membership.csv", index=False)

    numeric = Pipeline([("impute", SimpleImputer(strategy="median")),
                        ("scale", StandardScaler())])
    prep = ColumnTransformer([
        ("numeric", numeric, ["squalene_pct", "sonication_min"]),
        ("oil", OneHotEncoder(handle_unknown="ignore"), ["oil"]),
    ])
    pipe = Pipeline([("prep", prep), ("model", Ridge())])
    search = GridSearchCV(pipe, {"model__alpha": ALPHAS},
                          scoring="neg_mean_absolute_error", cv=cv, refit=True)
    search.fit(X_train, y_train, groups=groups)
    baseline = DummyRegressor(strategy="mean").fit(X_train, y_train)
    baseline_cv = -cross_val_score(DummyRegressor(strategy="mean"), X_train, y_train,
                                  groups=groups, cv=cv, scoring="neg_mean_absolute_error")
    tuning = []
    for j, params in enumerate(search.cv_results_["params"]):
        row = {"alpha": params["model__alpha"],
               "mean_mae_nm": -search.cv_results_["mean_test_score"][j]}
        row.update({f"fold_{i+1}_mae_nm": -search.cv_results_[f"split{i}_test_score"][j]
                    for i in range(5)})
        tuning.append(row)
    pd.DataFrame(tuning).to_csv(out / "alpha_cv.csv", index=False)

    report = batches.loc[test, ["batch_id", "campaign_id"]].copy()
    report["measured_nm"] = y_test.to_numpy()
    report["baseline_nm"] = baseline.predict(X_test)
    report["predicted_nm"] = search.predict(X_test)
    report["error_nm"] = report.predicted_nm - report.measured_nm
    report.to_csv(out / "external_predictions.csv", index=False)
    by_campaign = report.groupby("campaign_id").error_nm.agg(
        mae_nm=lambda e: e.abs().mean(), bias_nm="mean", n_batches="size")
    by_campaign.to_csv(out / "error_by_campaign.csv")
    external_mae = float(mean_absolute_error(report.measured_nm, report.predicted_nm))
    metrics = {
        "data_kind": "synthetic teaching example",
        "seed": SEED,
        "n_train_batches": int(train.sum()), "n_test_batches": int(test.sum()),
        "n_train_campaigns": 10, "n_test_campaigns": 2,
        "selected_alpha": search.best_params_["model__alpha"],
        "selection_cv_mae_nm": float(-search.best_score_),
        "baseline_cv_mae_nm": baseline_cv.tolist(),
        "baseline_value_nm": float(y_train.mean()),
        "baseline_external_mae_nm": float(mean_absolute_error(report.measured_nm, report.baseline_nm)),
        "external_mae_nm": external_mae,
        "external_rmse_nm": float(np.sqrt(mean_squared_error(report.measured_nm, report.predicted_nm))),
        "external_bias_nm": float(report.error_nm.mean()),
        "external_r2": float(r2_score(report.measured_nm, report.predicted_nm)),
        "n_external_abs_error_gt_5nm": int(report.error_nm.abs().gt(5).sum()),
        "max_external_abs_error_nm": float(report.error_nm.abs().max()),
        "versions": {"numpy": np.__version__, "pandas": pd.__version__, "scikit_learn": sklearn.__version__},
        "limitations": [
            "selection_cv_mae_nm участвовала в выборе alpha и не является внешней оценкой победителя.",
            "Два внешних дня не дают точного доверительного интервала качества новых дней.",
            "Порог 5 нм используется для описания ошибок, не является технологическим нормативом.",
        ],
    }
    # Контроль воспроизводимости чисел, перенесённых в презентацию.
    assert metrics["selected_alpha"] == 1
    np.testing.assert_allclose(external_mae, 2.90147659127922, rtol=0, atol=1e-8)
    np.testing.assert_allclose(metrics["selection_cv_mae_nm"], 2.7097895981052673, rtol=0, atol=1e-8)
    write_json(out / "metrics.json", metrics)
    return metrics


def manual_examples(out: Path) -> None:
    """Отдельные условные расчёты; не подменяют внешний тест генератора."""
    measured = np.array([118, 132, 147, 163], dtype=float)
    predicted = np.array([122, 128, 140, 156], dtype=float)
    errors = predicted - measured
    train_demo = np.array([100, 100, 100, 160], dtype=float)
    data = {
        "data_kind": "separate hypothetical examples",
        "variance_of_batch_mean_nm2": {str(m): 36 + 16 + 9 / m for m in [1, 3, 9]},
        "variance_floor_nm2": 52,
        "four_batch_errors_nm": errors.tolist(),
        "four_batch_mae_nm": float(abs(errors).mean()),
        "four_batch_rmse_nm": float(np.sqrt((errors ** 2).mean())),
        "four_batch_bias_nm": float(errors.mean()),
        "four_batch_r2": float(r2_score(measured, predicted)),
        "constant_loss_demo": [{"constant": float(c), "mae_nm": float(abs(train_demo-c).mean()),
                                "rmse_nm": float(np.sqrt(((train_demo-c)**2).mean()))}
                               for c in [train_demo.mean(), np.median(train_demo)]],
        "campaign_weighting": {"batch_weighted_mae_nm": (4 * 1 + 1 * 9) / 5,
                               "day_weighted_mae_nm": (1 + 9) / 2},
        "illustrative_predictive_distribution": {"assumption": "Y_new ~ N(134, 4^2), known predictive SD",
                                                 "interval_95_nm": [134-1.96*4, 134+1.96*4],
                                                 "probability_le_135": float(norm.cdf((135-134)/4))},
        "classification": {"tp": 7, "fn": 3, "fp": 8, "tn": 82,
                           "precision": 7/15, "recall": 7/10, "specificity": 82/90,
                           "accuracy": 89/100, "false_negative_cost": 10,
                           "false_positive_cost": 1, "total_cost": 3*10+8,
                           "probability_threshold": 1/11},
        "prevalence_shift": [{"prevalence": p, "tpr": .7, "fpr": 8/90,
                             "precision": .7*p/(.7*p+(8/90)*(1-p))} for p in [.1, .3]],
    }
    write_json(out / "manual_examples.json", data)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("lecture08-results"))
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    raw, batches = generate_data()
    raw.to_csv(args.out / "raw_measurements.csv", index=False)
    batches.to_csv(args.out / "batches.csv", index=False)
    metrics = validate_model(batches, args.out)
    manual_examples(args.out)
    print(f"alpha={metrics['selected_alpha']}; внешний MAE={metrics['external_mae_nm']:.6f} нм")
    print(f"CSV и JSON сохранены в {args.out.resolve()}")


if __name__ == "__main__":
    main()

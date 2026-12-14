#!/bin/sh
# Run only in a disposable offline CPU container. Never overwrite the deployed bundle.
set -eu
export IRT_ROUTER_ROOT=/tmp/irt-trial
export PYTHONPATH=/app/src:/app/training/v4
export PYTHONUNBUFFERED=1
export IRT_ROUTER_NUM_THREADS=4 OMP_NUM_THREADS=4 MKL_NUM_THREADS=4 OPENBLAS_NUM_THREADS=4 NUMEXPR_NUM_THREADS=4
export TOKENIZERS_PARALLELISM=false CUDA_VISIBLE_DEVICES="" HF_HUB_OFFLINE=1
# The CPU image ships the OpenMP runtime under torch/lib, outside the default loader path.
torchlib=$(python -c 'import sysconfig; print(sysconfig.get_path("platlib") + "/torch/lib")')
export LD_LIBRARY_PATH="$torchlib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
python -c 'import lightgbm, pytest'
mkdir "$IRT_ROUTER_ROOT"
cd "$IRT_ROUTER_ROOT"
mkdir training
cp -r /app/training/v3 training/
cp -r /app/artifacts /app/configs .
python /app/training/v4/restore.py
python training/v3/fit_irt.py
python training/v3/fit_irt_folds.py
python training/v3/prepare_features.py
mkdir -p /out/checkpoint/v3
cp data/v3/emb_rw.npy data/v3/emb_rw.ids.json data/v3/feat_rw.npz /out/checkpoint/v3/
python training/v3/train_predictor.py
python -m pytest -q -p no:cacheprovider /app/training/v4/test_trial.py
python /app/training/v4/evaluate.py
cp -r artifacts/predictor/v3 /out/predictor
cp artifacts/registry/models.json reports/v3/fit_irt.md results.json /out/
echo "Finished offline evaluation."

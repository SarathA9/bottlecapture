# Bottle water-mass model

Predicts grams of water in a bottle from one photo. Trained only on your BottleCapture data.

## What it does
- Starts from an ImageNet-pretrained EfficientNet-B0 (or ConvNeXt-Tiny) and fine-tunes it to output grams.
- Keeps every photo whole (pads to a square instead of cropping), so the base and the water line are never cut off.
- Light augmentation: small crops, mirror, small rotation, colour changes.
- Tests fairly: all photos of one fill stay together. Cross-validation holds out whole fills; the final check uses whole sessions you marked "validation" in the app.
- Never reads the professor's data during training.

## Run it on the OTH GPU workstation (DC-107)
Turn on the OTH VPN first. Then, in PowerShell on your laptop, copy the dataset
(photos AND .json files) into a new, dated folder, so no old photos get mixed in:
```
scp -r "C:\Users\sarat\Documents\Bottle Mass\BottleCapture Dataset" "s.adukkadukkam@oth-aw.de@ki-029.oth-aw.de:~/bottle_data_1122"
ssh s.adukkadukkam@oth-aw.de@ki-029.oth-aw.de
```
On the workstation:
```
git -C ~/bottlecapture pull || git clone https://github.com/SarathA9/bottlecapture.git ~/bottlecapture
bash ~/bottlecapture/ml/run_on_workstation.sh ~/bottle_data_1122
tail -f ~/bottle_runs/train.log        # Ctrl+C stops watching, not training
```
The first run shrinks every photo once into `~/bottle_cache` (a few minutes); later
runs reuse those copies. If ki-029 is busy or down, use ki-030, ki-031 or ki-032.

## Run it on Google Colab (free GPU)
1. Zip your `BottleCapture Dataset` folder (photos + .json files) and upload it to Google Drive.
2. In Colab: Runtime → Change runtime type → GPU.
3. Run:
```
from google.colab import drive; drive.mount('/content/drive')
!unzip -q "/content/drive/MyDrive/BottleCapture Dataset.zip" -d /content/
# upload the bottle_model folder to Drive too, then:
%cd "/content/drive/MyDrive/bottle_model"
!pip install -r requirements.txt
!python train.py --data "/content/BottleCapture Dataset" --cv 5 --out runs/cv     # honest check first
!python train.py --data "/content/BottleCapture Dataset" --out runs/final        # final model
```
4. Leave out a fill with a wrong label: `--exclude-fill B02_I01_S01_d10b6bb3_F01`.

## Long run: search for the best settings, honestly
```
source ~/bottle_venv/bin/activate
cd ~/bottlecapture/ml
setsid nohup python -u sweep.py --data ~/bottle_data --runs ~/bottle_runs/long > ~/bottle_runs/long/sweep.log 2>&1 &
```
- `lockbox_fills.json`: about 20% of each bottle's fills, chosen once before any experiment. No choice ever looks at them.
- Settings (output head, augmentation, network, resolution, learning rate) are compared by grouped 5-fold CV on the other fills only. Differences under 3 g count as a tie and the cheaper setting is kept.
- The winner trains 3 models on the non-lockbox fills; the lockbox is scored once (`LOCKBOX_LOG.md`). That is the honest number.
- Then 3 models train on all fills: `~/bottle_runs/long/final`. Use the folder with `evaluate.py --model ~/bottle_runs/long/final`; it averages them.
- Shared GPU: each step waits for 3 GB free and caps itself at 2.7 GB. Restarting the command skips finished steps.

## Reading the numbers
- **MAE per photo**: average error in grams. Compare it with the line "always guessing the average would score …". A model is only useful when it clearly beats that.
- **MAE of fill average**: error after averaging the photos of one fill.
- With only a dozen fills of one bottle, expect the model to be close to guessing the average. It needs many more fills and all bottles.

## The professor's data
Use `evaluate.py` on it once, at the very end, and only if you are allowed to. Do not change the model or settings because of that score; then it would no longer be a fair test.
```
python evaluate.py --model runs/final/model.pt --images "/path/to/professor photos" --out predictions.csv
```

## Videos → photos (`video_frames.py`)

The app's video mode uploads each fill video untouched to `Videos/<bottle>/<instance>/<session>/<F##>/` on Drive, with a label JSON next to it.
Download the `Videos` folder, then:

```bash
pip install opencv-python-headless   # once, inside the venv
python video_frames.py --videos "Videos" --out "VideoFrames" --per-stop 3 --sheet
```

Videos filmed at several stops with pauses are cut at the jumps between stops; each stop gives 3 photos (`--per-stop`) tagged with its spot and label side from the label file. A one-stop video gives 3 photos. Blurry and near-identical frames are dropped. Output: `<video>_P01.jpg` + `.json` in the app's photo format.
Point `train.py --data` at a folder that holds both the photo dataset and `VideoFrames`. All frames of a video share its `fill_id`, so grouped CV still holds out whole fills.
Check the `_sheet.jpg` contact sheets by eye before training.

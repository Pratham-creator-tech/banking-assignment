cd ..
git clone https://github.com/<your-username>/bank-recon-assignment.git test-clone
cd test-clone
docker compose up -d --wait
pip install -r requirements.txt
python src/run_pipeline.py
pytest
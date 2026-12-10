cd ..
git clone https://github.com/Pratham-creator-tech/banking-assignment.git
cd ..
docker compose up -d --wait
pip install -r requirements.txt
python scripts/run_pipeline.py
pytest
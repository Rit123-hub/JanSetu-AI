# HackFusion 4 mock data pack

Source: https://hackfusion.in/problem-statement (downloaded from the official
Mock Datasets section on 22 December 2026).

The three files included under data/raw in the local upgrade are deliberately
synthetic organiser-provided records, not real government data:
- grievance_category_master.csv: 30 category rules
- department_directory.csv: 20 departments (mock contacts)
- mock_grievance_history.csv: 800 historical examples

The guide describes the join IDs, policy rules and workflow:
https://hackfusion.in/assets/dataset_Guide-iAK6N8XS.pdf

Official file URLs observed in the download section:
- https://hackfusion.in/assets/grievance_category_master-BBrN-qEO.csv
- https://hackfusion.in/assets/department_directory-CyhHxWN9.csv
- https://hackfusion.in/assets/mock_grievance_history-DQoWAPK0.csv

Use these or the current links on the official website if renamed. Save each
under its un-hashed filename in data/raw. Alternatively set JANSETU_DATA_DIR
to a folder containing these three filenames. Restart the local application.
The original repository ignores data/raw. The evaluation package supplies the CSVs under Database/raw. Do not contact mock channels.
The judge evaluation scenarios will be different from the development pack.

SHA-256 of retrieved source files:
grievance_category_master.csv ac74d7cf079cba9f1d4d668151be216285b42eac82a6e021c1fd0c6404e74c94
department_directory.csv b4d2be047f36ad622db6fdedd98284b4c3b20996321df671a4a9e21b162938b1
mock_grievance_history.csv 75c0dc27811ea86db86975f81e061a1940b7dbb8a1eeadf1c02e0b1754d3418e

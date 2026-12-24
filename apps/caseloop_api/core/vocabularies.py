from typing import Literal


Category = Literal["Civil Law", "Criminal Law", "Family Law", "Property Law", "Corporate & Commercial",
                   "Labour & Employment", "Tax Law", "Intellectual Property", "Consumer Protection",
                   "Banking & Finance", "Environmental Law", "Cyber Law", "Constitutional Law",
                   "Immigration", "Arbitration & Mediation", "Other"]

# CaseLoop serves only Bangalore for now, so the web app hides its city fields and sends
# this value. Bring back the city fields there before adding a second city.
City = Literal["Bangalore"]

Assistance = Literal["Legal Consultation", "Court Representation", "Document Drafting", "Legal Notice",
                     "Contract Review", "Dispute Resolution", "Compliance Advisory", "Due Diligence", "Other"]

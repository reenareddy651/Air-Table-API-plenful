import json
from typing import List, Dict, Any

from fastapi import FastAPI, HTTPException, Depends
from pydantic import BaseModel
from sqlalchemy import create_engine, Column, Integer, String, ForeignKey, Text
from sqlalchemy.orm import declarative_base, relationship, sessionmaker, Session

Database_URL = "sqlite:///database.db"

engine = create_engine(
    Database_URL,
    connect_args={"check_same_thread": False}
)

SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine
)

Base = declarative_base()


class TableDefinition(Base):
    __tablename__ = "tables"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False)

    columns = relationship("ColumnDefinition", back_populates="table", cascade="all, delete-orphan")
    rows = relationship("TableRow", back_populates="table", cascade="all, delete-orphan")


class ColumnDefinition(Base):
    __tablename__ = "columns"

    id = Column(Integer, primary_key=True, index=True)
    table_id = Column(Integer, ForeignKey("tables.id"), nullable=False)
    name = Column(String, nullable=False)
    type = Column(String, nullable=False)

    table = relationship("TableDefinition", back_populates="columns")


class TableRow(Base):
    __tablename__ = "rows"

    id = Column(Integer, primary_key=True, index=True)
    table_id = Column(Integer, ForeignKey("tables.id"), nullable=False)
    data_json = Column(Text, nullable=False)

    table = relationship("TableDefinition", back_populates="rows")


Base.metadata.create_all(bind=engine)

app = FastAPI(title="Tiny Airtable API")


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class CreateColumnRequest(BaseModel):
    name: str
    type: str


class CreateTableRequest(BaseModel):
    name: str
    columns: List[CreateColumnRequest]


ALLOWED_TYPES = {"string", "number", "boolean"}


def validate_schema(columns: List[CreateColumnRequest]) -> None:
    seen_names = set()

    for column in columns:
        if column.name in seen_names:
            raise HTTPException(status_code=400, detail=f"Duplicate column name: {column.name}")

        if column.type not in ALLOWED_TYPES:
            raise HTTPException(status_code=400, detail=f"Invalid column type for '{column.name}': {column.type}")

        seen_names.add(column.name)


def validate_row_data(schema_columns: List[ColumnDefinition], row_data: Dict[str, Any]) -> None:
    schema_map = {column.name: column.type for column in schema_columns}

    for key in row_data.keys():
        if key not in schema_map:
            raise HTTPException(status_code=400, detail=f"Unknown field: {key}")

    for column_name in schema_map.keys():
        if column_name not in row_data:
            raise HTTPException(status_code=400, detail=f"Missing required field: {column_name}")

    for field_name, field_type in schema_map.items():
        value = row_data[field_name]

        if field_type == "string":
            if not isinstance(value, str):
                raise HTTPException(status_code=400, detail=f"Field '{field_name}' must be a string")

        elif field_type == "number":
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise HTTPException(status_code=400, detail=f"Field '{field_name}' must be a number")

        elif field_type == "boolean":
            if not isinstance(value, bool):
                raise HTTPException(status_code=400, detail=f"Field '{field_name}' must be a boolean")


@app.post("/tables")
def create_table(request: CreateTableRequest, db: Session = Depends(get_db)):
    validate_schema(request.columns)

    db_table = TableDefinition(name=request.name)
    db.add(db_table)
    db.flush()

    for column in request.columns:
        db_column = ColumnDefinition(
            table_id=db_table.id,
            name=column.name,
            type=column.type
        )
        db.add(db_column)

    db.commit()

    return {"table_id": db_table.id}


@app.post("/tables/{table_id}/rows")
def insert_row(table_id: int, row_data: Dict[str, Any], db: Session = Depends(get_db)):
    db_table = db.query(TableDefinition).filter(TableDefinition.id == table_id).first()

    if not db_table:
        raise HTTPException(status_code=404, detail="Table not found")

    schema_columns = db.query(ColumnDefinition).filter(ColumnDefinition.table_id == table_id).all()

    validate_row_data(schema_columns, row_data)

    row_json = json.dumps(row_data)

    db_row = TableRow(table_id=table_id, data_json=row_json)

    db.add(db_row)
    db.commit()
    db.refresh(db_row)

    return {
        "id": db_row.id,
        "table_id": table_id,
        "data": row_data
    }


@app.get("/tables/{table_id}/rows")
def get_rows(table_id: int, db: Session = Depends(get_db)):
    db_table = db.query(TableDefinition).filter(TableDefinition.id == table_id).first()

    if not db_table:
        raise HTTPException(status_code=404, detail="Table not found")

    db_rows = db.query(TableRow).filter(TableRow.table_id == table_id).all()

    result = []
    for row in db_rows:
        result.append({
            "id": row.id,
            "table_id": row.table_id,
            "data": json.loads(row.data_json)
        })

    return result
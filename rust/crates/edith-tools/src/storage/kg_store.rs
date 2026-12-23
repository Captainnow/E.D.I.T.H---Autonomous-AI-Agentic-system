//! Thread-safe SQLite knowledge graph store mirroring
//! `edith.tools.storage.knowledge_graph.KnowledgeGraphMemory` 1:1.

use parking_lot::Mutex;
use rusqlite::{params, Connection};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::time::{SystemTime, UNIX_EPOCH};

fn now_secs() -> f64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_secs_f64()
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct KgEntity {
    pub entity_id: String,
    pub entity_type: String,
    pub name: String,
    #[serde(default)]
    pub properties: Value,
    #[serde(default)]
    pub created_at: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct KgRelation {
    pub source_id: String,
    pub target_id: String,
    pub relation_type: String,
    #[serde(default = "default_weight")]
    pub weight: f64,
    #[serde(default)]
    pub properties: Value,
    #[serde(default)]
    pub created_at: f64,
}

fn default_weight() -> f64 {
    1.0
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct KgQueryResult {
    pub entities: Vec<KgEntity>,
    pub relations: Vec<KgRelation>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct KgSearchHit {
    pub key: String,
    pub content: String,
    pub score: f64,
    pub metadata: Value,
}

pub struct KnowledgeGraphStore {
    conn: Mutex<Connection>,
}

impl KnowledgeGraphStore {
    pub fn open(db_path: &str) -> Result<Self, String> {
        let conn = if db_path == ":memory:" {
            Connection::open_in_memory().map_err(|e| e.to_string())?
        } else {
            if let Some(parent) = std::path::Path::new(db_path).parent() {
                if !parent.as_os_str().is_empty() {
                    let _ = std::fs::create_dir_all(parent);
                }
            }
            Connection::open(db_path).map_err(|e| e.to_string())?
        };
        conn.execute_batch(
            "CREATE TABLE IF NOT EXISTS entities (
                entity_id   TEXT PRIMARY KEY,
                entity_type TEXT NOT NULL,
                name        TEXT NOT NULL,
                properties  TEXT DEFAULT '{}',
                created_at  REAL
            );
            CREATE TABLE IF NOT EXISTS relations (
                id            INTEGER PRIMARY KEY,
                source_id     TEXT NOT NULL,
                target_id     TEXT NOT NULL,
                relation_type TEXT NOT NULL,
                weight        REAL DEFAULT 1.0,
                properties    TEXT DEFAULT '{}',
                created_at    REAL,
                FOREIGN KEY (source_id) REFERENCES entities(entity_id),
                FOREIGN KEY (target_id) REFERENCES entities(entity_id)
            );
            CREATE INDEX IF NOT EXISTS idx_relations_source ON relations(source_id);
            CREATE INDEX IF NOT EXISTS idx_relations_target ON relations(target_id);
            CREATE INDEX IF NOT EXISTS idx_relations_type ON relations(relation_type);
            CREATE INDEX IF NOT EXISTS idx_entities_type ON entities(entity_type);",
        )
        .map_err(|e| e.to_string())?;
        Ok(Self {
            conn: Mutex::new(conn),
        })
    }

    fn row_to_entity(row: &rusqlite::Row<'_>) -> rusqlite::Result<KgEntity> {
        let props_str: Option<String> = row.get(3)?;
        let properties = props_str
            .as_deref()
            .and_then(|s| serde_json::from_str(s).ok())
            .unwrap_or_else(|| serde_json::json!({}));
        Ok(KgEntity {
            entity_id: row.get(0)?,
            entity_type: row.get(1)?,
            name: row.get(2)?,
            properties,
            created_at: row.get::<_, Option<f64>>(4)?.unwrap_or(0.0),
        })
    }

    fn get_entity_locked(conn: &Connection, entity_id: &str) -> Result<Option<KgEntity>, String> {
        match conn.query_row(
            "SELECT entity_id, entity_type, name, properties, created_at
             FROM entities WHERE entity_id = ?1",
            params![entity_id],
            Self::row_to_entity,
        ) {
            Ok(e) => Ok(Some(e)),
            Err(rusqlite::Error::QueryReturnedNoRows) => Ok(None),
            Err(e) => Err(e.to_string()),
        }
    }

    pub fn add_entity(&self, entity: &KgEntity) -> Result<(), String> {
        let ts = if entity.created_at == 0.0 {
            now_secs()
        } else {
            entity.created_at
        };
        let props_json = serde_json::to_string(&if entity.properties.is_null() {
            serde_json::json!({})
        } else {
            entity.properties.clone()
        })
        .unwrap_or_else(|_| "{}".to_string());
        let conn = self.conn.lock();
        conn.execute(
            "INSERT OR REPLACE INTO entities (entity_id, entity_type, name, properties, created_at)
             VALUES (?1, ?2, ?3, ?4, ?5)",
            params![entity.entity_id, entity.entity_type, entity.name, props_json, ts],
        )
        .map_err(|e| e.to_string())?;
        Ok(())
    }

    pub fn get_entity(&self, entity_id: &str) -> Result<Option<KgEntity>, String> {
        let conn = self.conn.lock();
        Self::get_entity_locked(&conn, entity_id)
    }

    pub fn add_relation(&self, rel: &KgRelation) -> Result<(), String> {
        let ts = if rel.created_at == 0.0 {
            now_secs()
        } else {
            rel.created_at
        };
        let props_json = serde_json::to_string(&if rel.properties.is_null() {
            serde_json::json!({})
        } else {
            rel.properties.clone()
        })
        .unwrap_or_else(|_| "{}".to_string());
        let conn = self.conn.lock();
        conn.execute(
            "INSERT INTO relations (source_id, target_id, relation_type, weight, properties, created_at)
             VALUES (?1, ?2, ?3, ?4, ?5, ?6)",
            params![rel.source_id, rel.target_id, rel.relation_type, rel.weight, props_json, ts],
        )
        .map_err(|e| e.to_string())?;
        Ok(())
    }

    pub fn search(&self, query: &str, top_k: usize) -> Result<Vec<KgSearchHit>, String> {
        let like = format!("%{query}%");
        let conn = self.conn.lock();
        let mut stmt = conn
            .prepare(
                "SELECT entity_id, entity_type, name, properties, created_at
                 FROM entities
                 WHERE name LIKE ?1 OR entity_type LIKE ?1 OR properties LIKE ?1
                 LIMIT ?2",
            )
            .map_err(|e| e.to_string())?;
        let rows = stmt
            .query_map(params![like, top_k as i64], Self::row_to_entity)
            .map_err(|e| e.to_string())?;
        let mut out = Vec::new();
        for row in rows {
            let e = row.map_err(|err| err.to_string())?;
            let content = e
                .properties
                .get("content")
                .and_then(Value::as_str)
                .unwrap_or("")
                .to_string();
            out.push(KgSearchHit {
                key: e.entity_id,
                content,
                score: 1.0,
                metadata: serde_json::json!({
                    "entity_type": e.entity_type,
                    "name": e.name,
                }),
            });
        }
        Ok(out)
    }

    pub fn delete(&self, key: &str) -> Result<bool, String> {
        let conn = self.conn.lock();
        conn.execute(
            "DELETE FROM relations WHERE source_id = ?1 OR target_id = ?1",
            params![key],
        )
        .map_err(|e| e.to_string())?;
        let changed = conn
            .execute("DELETE FROM entities WHERE entity_id = ?1", params![key])
            .map_err(|e| e.to_string())?;
        Ok(changed > 0)
    }

    pub fn clear(&self) -> Result<(), String> {
        let conn = self.conn.lock();
        conn.execute("DELETE FROM relations", [])
            .map_err(|e| e.to_string())?;
        conn.execute("DELETE FROM entities", [])
            .map_err(|e| e.to_string())?;
        Ok(())
    }

    pub fn neighbors(
        &self,
        entity_id: &str,
        relation_type: Option<&str>,
        direction: &str,
        limit: usize,
    ) -> Result<Vec<KgEntity>, String> {
        let conn = self.conn.lock();
        let mut out = Vec::new();

        if direction == "out" || direction == "both" {
            let ids: Vec<String> = if let Some(rt) = relation_type {
                let mut stmt = conn
                    .prepare(
                        "SELECT target_id FROM relations
                         WHERE source_id = ?1 AND relation_type = ?2 LIMIT ?3",
                    )
                    .map_err(|e| e.to_string())?;
                let rows = stmt
                    .query_map(params![entity_id, rt, limit as i64], |r| r.get(0))
                    .map_err(|e| e.to_string())?;
                let v: Vec<String> = rows.filter_map(Result::ok).collect();
                v
            } else {
                let mut stmt = conn
                    .prepare("SELECT target_id FROM relations WHERE source_id = ?1 LIMIT ?2")
                    .map_err(|e| e.to_string())?;
                let rows = stmt
                    .query_map(params![entity_id, limit as i64], |r| r.get(0))
                    .map_err(|e| e.to_string())?;
                let v: Vec<String> = rows.filter_map(Result::ok).collect();
                v
            };
            for id in ids {
                if let Some(e) = Self::get_entity_locked(&conn, &id)? {
                    out.push(e);
                }
            }
        }

        if direction == "in" || direction == "both" {
            let ids: Vec<String> = if let Some(rt) = relation_type {
                let mut stmt = conn
                    .prepare(
                        "SELECT source_id FROM relations
                         WHERE target_id = ?1 AND relation_type = ?2 LIMIT ?3",
                    )
                    .map_err(|e| e.to_string())?;
                let rows = stmt
                    .query_map(params![entity_id, rt, limit as i64], |r| r.get(0))
                    .map_err(|e| e.to_string())?;
                let v: Vec<String> = rows.filter_map(Result::ok).collect();
                v
            } else {
                let mut stmt = conn
                    .prepare("SELECT source_id FROM relations WHERE target_id = ?1 LIMIT ?2")
                    .map_err(|e| e.to_string())?;
                let rows = stmt
                    .query_map(params![entity_id, limit as i64], |r| r.get(0))
                    .map_err(|e| e.to_string())?;
                let v: Vec<String> = rows.filter_map(Result::ok).collect();
                v
            };
            for id in ids {
                if id != entity_id {
                    if let Some(e) = Self::get_entity_locked(&conn, &id)? {
                        out.push(e);
                    }
                }
            }
        }

        out.truncate(limit);
        Ok(out)
    }

    pub fn query_pattern(
        &self,
        entity_type: Option<&str>,
        relation_type: Option<&str>,
        limit: usize,
    ) -> Result<KgQueryResult, String> {
        let conn = self.conn.lock();
        let mut entities = Vec::new();
        let mut relations = Vec::new();

        if let Some(et) = entity_type {
            let mut stmt = conn
                .prepare(
                    "SELECT entity_id, entity_type, name, properties, created_at
                     FROM entities WHERE entity_type = ?1 LIMIT ?2",
                )
                .map_err(|e| e.to_string())?;
            let rows = stmt
                .query_map(params![et, limit as i64], Self::row_to_entity)
                .map_err(|e| e.to_string())?;
            for row in rows {
                entities.push(row.map_err(|e| e.to_string())?);
            }
        }

        if let Some(rt) = relation_type {
            let mut stmt = conn
                .prepare(
                    "SELECT source_id, target_id, relation_type, weight, properties, created_at
                     FROM relations WHERE relation_type = ?1 LIMIT ?2",
                )
                .map_err(|e| e.to_string())?;
            let rows = stmt
                .query_map(params![rt, limit as i64], |row| {
                    let props_str: Option<String> = row.get(4)?;
                    let properties = props_str
                        .as_deref()
                        .and_then(|s| serde_json::from_str(s).ok())
                        .unwrap_or_else(|| serde_json::json!({}));
                    Ok(KgRelation {
                        source_id: row.get(0)?,
                        target_id: row.get(1)?,
                        relation_type: row.get(2)?,
                        weight: row.get(3)?,
                        properties,
                        created_at: row.get::<_, Option<f64>>(5)?.unwrap_or(0.0),
                    })
                })
                .map_err(|e| e.to_string())?;
            for row in rows {
                relations.push(row.map_err(|e| e.to_string())?);
            }
        }

        Ok(KgQueryResult {
            entities,
            relations,
        })
    }

    pub fn entity_count(&self) -> Result<usize, String> {
        let conn = self.conn.lock();
        let count: i64 = conn
            .query_row("SELECT COUNT(*) FROM entities", [], |r| r.get(0))
            .map_err(|e| e.to_string())?;
        Ok(count as usize)
    }

    pub fn relation_count(&self) -> Result<usize, String> {
        let conn = self.conn.lock();
        let count: i64 = conn
            .query_row("SELECT COUNT(*) FROM relations", [], |r| r.get(0))
            .map_err(|e| e.to_string())?;
        Ok(count as usize)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_kg_store_crud_and_neighbors() {
        let kg = KnowledgeGraphStore::open(":memory:").unwrap();
        kg.add_entity(&KgEntity {
            entity_id: "a".into(),
            entity_type: "concept".into(),
            name: "Alpha".into(),
            properties: serde_json::json!({"content": "hello world"}),
            created_at: 0.0,
        })
        .unwrap();
        kg.add_entity(&KgEntity {
            entity_id: "b".into(),
            entity_type: "concept".into(),
            name: "Beta".into(),
            properties: serde_json::json!({}),
            created_at: 0.0,
        })
        .unwrap();
        kg.add_relation(&KgRelation {
            source_id: "a".into(),
            target_id: "b".into(),
            relation_type: "uses".into(),
            weight: 1.0,
            properties: serde_json::json!({}),
            created_at: 0.0,
        })
        .unwrap();
        assert_eq!(kg.entity_count().unwrap(), 2);
        assert_eq!(kg.relation_count().unwrap(), 1);
        assert_eq!(kg.neighbors("a", Some("uses"), "out", 10).unwrap().len(), 1);
        assert_eq!(kg.search("hello", 5).unwrap().len(), 1);
        assert!(kg.delete("a").unwrap());
        assert_eq!(kg.entity_count().unwrap(), 1);
    }
}

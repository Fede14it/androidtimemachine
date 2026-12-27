package org.androidtimemachine.companion.data

import android.content.Context
import androidx.room.Dao
import androidx.room.Database
import androidx.room.Entity
import androidx.room.Insert
import androidx.room.OnConflictStrategy
import androidx.room.PrimaryKey
import androidx.room.Query
import androidx.room.Room
import androidx.room.RoomDatabase
import kotlinx.coroutines.flow.Flow

/** Hash of a file, valid while its size and modification time stay the same. */
@Entity(tableName = "file_hashes")
data class FileHash(
    @PrimaryKey val path: String,
    val size: Long,
    val modifiedMs: Long,
    val sha256: String,
    /** Last run that saw this file; entries of deleted files are purged. */
    val seenAt: Long,
)

@Entity(tableName = "runs")
data class Run(
    @PrimaryKey(autoGenerate = true) val id: Long = 0,
    val kind: String,
    val startedAt: Long,
    val finishedAt: Long,
    val success: Boolean,
    val message: String,
)

@Dao
interface HashDao {
    @Query("SELECT * FROM file_hashes WHERE path = :path")
    suspend fun find(path: String): FileHash?

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun put(hash: FileHash)

    @Query("UPDATE file_hashes SET seenAt = :at WHERE path = :path")
    suspend fun touch(path: String, at: Long)

    @Query("DELETE FROM file_hashes WHERE seenAt < :before")
    suspend fun purge(before: Long)
}

@Dao
interface RunDao {
    @Insert
    suspend fun add(run: Run)

    @Query("SELECT * FROM runs ORDER BY id DESC LIMIT 20")
    fun recent(): Flow<List<Run>>
}

@Database(entities = [FileHash::class, Run::class], version = 1)
abstract class CompanionDatabase : RoomDatabase() {
    abstract fun hashes(): HashDao
    abstract fun runs(): RunDao

    companion object {
        fun open(context: Context): CompanionDatabase =
            Room.databaseBuilder(context, CompanionDatabase::class.java, "companion.db").build()
    }
}

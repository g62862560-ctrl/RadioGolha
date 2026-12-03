package com.radiogolha

import org.json.JSONArray
import org.junit.Assert.assertEquals
import org.junit.Test

class LegacyStationCompatibilityTest {
    @Test
    fun productionStationJsonPreservesOrderNamesUrlsAndFavorites() {
        val legacy = """
            [
              {"name":"گل‌ها","url":"mms://www.radiogolha.net/RadioGolha","favorite":true},
              {"name":"Custom station","url":"https://example.test/live?quality=high&format=mp3","favorite":false}
            ]
        """.trimIndent()
        val stations = StationStore.parse(legacy)
        assertEquals(listOf(
            Station("گل‌ها", "mms://www.radiogolha.net/RadioGolha", true),
            Station("Custom station", "https://example.test/live?quality=high&format=mp3", false),
        ), stations)

        val saved = JSONArray(StationStore.toJson(stations))
        for (i in stations.indices) {
            val row = saved.getJSONObject(i)
            assertEquals(setOf("name", "url", "favorite"), row.keys().asSequence().toSet())
            assertEquals(stations[i].name, row.get("name"))
            assertEquals(stations[i].url, row.get("url"))
            assertEquals(stations[i].favorite, row.get("favorite"))
        }
    }

    @Test
    fun intentionallyEmptyProductionStationListRemainsEmpty() {
        assertEquals(emptyList<Station>(), StationStore.parse("[ ]\n"))
    }
}

import ee
from flask import Flask, jsonify
from flask_cors import CORS
import threading

# ======================================
# INIT
# ======================================
ee.Initialize(project='webgis-gowa1')

app = Flask(__name__)
CORS(app)

CACHE = {}
LOCK = threading.Lock()

gowa = ee.FeatureCollection(
    "projects/ee-khaidirmuktamar234/assets/batas_kelurahan_gowa"
).geometry()

def get_landcover(tahun):

    start = ee.Date.fromYMD(tahun, 1, 1)
    end   = ee.Date.fromYMD(tahun, 12, 31)

    if tahun <= 2017:
        landsat = (ee.ImageCollection('LANDSAT/LC08/C02/T1_L2')
            .filterDate(start, end)
            .filterBounds(gowa)
            .filter(ee.Filter.lt('CLOUD_COVER', 20))
            .median())

        scaled = (landsat
            .select(['SR_B3','SR_B4','SR_B5','SR_B6'])
            .multiply(0.0000275)
            .add(-0.2))

        ndvi  = scaled.normalizedDifference(['SR_B5','SR_B4'])
        mndwi = scaled.normalizedDifference(['SR_B3','SR_B6'])
        ndbi  = scaled.normalizedDifference(['SR_B6','SR_B5'])

        image = ndvi.addBands([mndwi, ndbi]).rename(['NDVI','MNDWI','NDBI'])
        scale = 30

    else:
        s2 = (ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED")
            .filterDate(start, end)
            .filterBounds(gowa)
            .filter(ee.Filter.lt('CLOUDY_PIXEL_PERCENTAGE', 20))
            .select(['B3','B4','B8','B11'])
            .median()
            .divide(10000))

        ndvi  = s2.normalizedDifference(['B8','B4'])
        mndwi = s2.normalizedDifference(['B3','B11'])
        ndbi  = s2.normalizedDifference(['B11','B8'])

        image = ndvi.addBands([mndwi, ndbi]).rename(['NDVI','MNDWI','NDBI'])
        scale = 30  # 🔥 dipaksa 30 biar cepat

    classified = image.expression(
        "(MNDWI > 0.1) ? 3"
        ":(NDBI > NDVI) ? 1"
        ":(NDVI > 0.35) ? 2"
        ":4",
        {
            'NDVI': image.select('NDVI'),
            'MNDWI': image.select('MNDWI'),
            'NDBI': image.select('NDBI')
        }
    ).rename('kelas')

    return classified.clip(gowa), scale

def get_area(image, scale):

    area_image = ee.Image.pixelArea().addBands(image)

    stats = area_image.reduceRegion(
        reducer=ee.Reducer.sum().group(
            groupField=1,
            groupName='kelas'
        ),
        geometry=gowa,
        scale=scale,
        bestEffort=True,
        tileScale=4,
        maxPixels=1e13
    )

    groups = ee.List(stats.get('groups'))

    def format_result(item):
        item = ee.Dictionary(item)
        luas_m2 = ee.Number(item.get('sum'))
        luas_ha = luas_m2.divide(10000)

        return ee.Dictionary({
            'kelas': item.get('kelas'),
            'luas_ha': luas_ha
        })

    return groups.map(format_result)

@app.route('/landcover/<int:tahun>')
def landcover(tahun):

    with LOCK:
        if tahun in CACHE:
            print(f"[CACHE HIT] {tahun}")
            return jsonify(CACHE[tahun])

    print(f"[PROCESSING] {tahun}")

    image, scale = get_landcover(tahun)

    map_id = image.getMapId({
        'min': 1,
        'max': 4,
        'palette': ['ff0000','008000','0000ff','ffff00']
    })

    try:
        area = get_area(image, scale).getInfo()
    except Exception as e:
        return jsonify({"error": str(e)})

    result = {
        "tahun": tahun,
        "tile_url": map_id['tile_fetcher'].url_format,
        "area": area
    }

    with LOCK:
        CACHE[tahun] = result

    return jsonify(result)

@app.route('/landcover-all')
def landcover_all():

    data = {}

    for tahun in range(2015, 2026):
        if tahun in CACHE:
            data[tahun] = CACHE[tahun]["area"]

    return jsonify(data)

if __name__ == "__main__":
    app.run(debug=True, port=5000)
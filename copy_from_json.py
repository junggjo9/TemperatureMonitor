import logging
logging.basicConfig(format="%(asctime)s (%(levelname)s) : %(message)s",
                         datefmt="%Y-%m-%d %H:%M:%S",
                         level=logging.INFO)



def copyFromJSONtoSqlite(sqlite_dev:list, 
                         device_json:str,
                         record_dir:str = "data_records/",
                         load_only:list = []):
    from read_sensor import loadSensorsFromJSON

    json_dev = loadSensorsFromJSON(json_config = device_json,
                                   restrict = load_only)
    logging.info("copyFromJSONtoSqlite() - Update databases from cloud")
    for dev in range(len(json_dev)):
        json_dev[dev].load_local_db(record_dir)
        for sql in range(len(sqlite_dev)):
            if sqlite_dev[sql].copyFromJSONtoSqlite(json_dev[dev]):  
                break
        json_dev[dev] = None


if __name__ == "__main__":
    from sync_database import setupSmartDevices, setupArgParser
    args = setupArgParser().parse_args()
    sqlite_dev = setupSmartDevices(db_file=args.dataBase)

    copyFromJSONtoSqlite(sqlite_dev = setupSmartDevices(db_file=args.dataBase),
                         device_json = args.deviceJSON,
                         record_dir = "data_records/")
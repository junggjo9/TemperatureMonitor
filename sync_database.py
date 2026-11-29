from database import Database, DeviceVariable, VariableDataType
from dbConnection import QueryOrder, Order
from read_sensor import deviceIP, pingIP

from datetime import datetime, timedelta
from time import sleep
from threading import Thread
from os.path import getmtime, exists
from os import system, listdir

import logging, json
logging.basicConfig(format="%(asctime)s (%(levelname)s) : %(message)s",
                         datefmt="%Y-%m-%d %H:%M:%S",
                         level=logging.INFO)




### Class to represent the smart home devices (Read mode)
class SmartHomeDevice(Thread):
    def __init__(self,
                 db: Database, 
                 device_id: int):

        Thread.__init__(self)
        self.__id = device_id
        self.__db = db
        device_record = self.sqlDB.fetchFromTable(tableName="devices", 
                                                columns=["tuya_id", "name", "mac_address", "product_name", 
                                                         "battery_state", "icon", "parent_id", "node_id",
                                                         "api_version", "tuya_key"],                            
                                                conditions=[f"\"{self.primaryKey('devices')}\"={device_id}"])[0]
        self.__tuya_id = device_record[0]
        self.__name = device_record[1]
        self.__mac_address = device_record[2]
        self.__product_name = device_record[3]
        self.__battery_state = device_record[4]
        self.__icon = device_record[5]
        self.__parent_id = device_record[6]
        self.__node_id = device_record[7]
        self.__api = device_record[8]  / 10 if device_record[8] is not None else None 
        self.__tuya_key = device_record[9]

        #### Use the parent_id to assign a mac address
        if self.__parent_id is not None and self.__mac_address is None:
            parent_mac = [ x for x in self.sqlDB.fetchFromTable(tableName = "devices",
                                                                columns= ["mac_address"],
                                                                conditions=[f"tuya_id='{self.__parent_id}'"])][0][0]
            logging.debug(f"SmartHomeDevce() - {self.name} has parent {self.__parent_id} with mac {parent_mac}")
            self.__mac_address = parent_mac
        
        self.__variables = self.dbConnection.loadVariables(variable_ids = 
                [x[0] for x in db.sqlDB.fetchFromTable(tableName="device_variables",
                                                       columns=["variable"],
                                                       conditions=[f"\"device\"={device_id}"])])
        #### Flag to end the thread
        self.__shut_down = True
        ### Instance to the tuya device
        self.__tuya_connection = None
        #### Check the time from the last json cloud update
        self.__last_json_backup = datetime.fromtimestamp(0)
        ### first data time stamp
        self.__time_first = datetime.now() 
        ### last data time stamp
        self.__time_last = datetime.fromtimestamp(0)
        ### Empty dataset
        self.__empty = True

        first_record = [x[0] for x in self.sqlDB.fetchFromTable(tableName="data_records", columns=["record_time"],
                                               conditions=[f"\"device\"={self.device_id}"],
                                               order=[QueryOrder(column="record_time", order=Order.ASC)],
                                               limit = 1)]
        if len(first_record) == 0:
            logging.debug(f"SmartHomeDevice() - No record has been stored for {self.name}")
            return

        self.__time_first = datetime.fromtimestamp(first_record[0])

        last_record = [x[0] for x in self.sqlDB.fetchFromTable(tableName="data_records", columns=["record_time"],
                                               conditions=[f"\"device\"={self.device_id}"],
                                               order=[QueryOrder(column="record_time", order=Order.DESC)],
                                               limit = 1)]
        
        self.__time_last = datetime.fromtimestamp(last_record[0])
        self.__empty = False

    @property
    def empty(self): return self.__empty
    @property
    def tuya_id(self): return self.__tuya_id
    @property
    def device_id(self) : return self.__id
    @property
    def name(self): return self.__name
    @property
    def dbConnection(self): return self.__db
    @property
    def sqlDB(self): return self.dbConnection.sqlDB
    @property
    def dataFields(self): return self.__variables
    @property
    def earliestRecord(self): return self.__time_first
    @property
    def latestRecord(self): return self.__time_last
    @property
    def mac_address(self) : return self.__mac_address
    @property
    def node_id(self): return self.__node_id
    @property
    def api_version(self): return self.__api
    @property
    def ip_address(self):
        from read_sensor import deviceIP
        return deviceIP(mac = self.mac_address) if self.mac_address is not None else "255.255.255.3"
    @property
    def tuya_key(self): return self.__tuya_key
   

    def shutDown(self):
        if not self.__shut_down: 
            logging.info(f"Shut down {self.name}")
        self.__shut_down = True

    def primaryKey(self, tableName):
        return self.sqlDB.primaryKey(tableName).column_name

    def dataField(self, field_name: str):
        for f in self.dataFields:
            if f.name == field_name: return f
        return None
    def storeRecord(self,
                    data_field: DeviceVariable,
                    record_time: datetime,
                    value):
        if data_field.name not in ["va_temperature", "va_humidity", "battery_percentage" , "battery_state"
                                ## Radiator power consumption
                                   "cur_current", "cur_voltage", "cur_power", "add_ele",
                                    ### Radiator calibration
                                    "power_coe", "electricity_coe", "electric_coe", 
                                   ]: return 0
        
        if data_field.dataType == VariableDataType.STRING:
            logging.debug(f"storeRecord() - String storage is not yet supported. Cannot store field {data_field.name}")
            return False
        elif data_field.dataType == VariableDataType.ENUM:
            logging.debug(f"storeRecord() - Find enum value field {data_field.name} for {value} in {data_field.choices}")
            value = data_field.choices.index(value)
        elif data_field.dataType == VariableDataType.SWITCH:
            value = 0 if value.lower() == "false" else 1

        if data_field.name.find("battery") != -1:
            if self.__battery_state != value:
                self.dbConnection.updateBattery(device_id = self.device_id, battery_state = value)
                self.__battery_state = value
                return True
            return False
        
        if not self.dbConnection.insertDataRecord(device = self.device_id,
                        variable = data_field.id, record_time = record_time,
                        value = value):
            return False

        if self.__time_last < record_time or self.empty:
            self.__time_last = record_time

        if self.__time_first  > record_time or self.empty:
            self.__time_first = record_time
        self.__empty = False

        return True
    
    def payload(self, 
                data_field: DeviceVariable,
                start_time = datetime.fromtimestamp(0),
                end_time = datetime.now(),
                padEdges = True):
        """Fetch the records of a data field in [start_time, end_time]. If padEdges is set, the first & last
           values are copied to start_time & end_time. This is fine for state-like quantities (temperature, ...),
           but must be disabled for incremental quantities (e.g. consumed energy) as it double counts them."""
        records =  self.dbConnection.fetchRecords(device = self.device_id,
                                                  variable = data_field.id,
                                                  start_time = start_time,
                                                  end_time = end_time)
        if len(records) == 0: return records
        if padEdges and self.earliestRecord < start_time:
            records.insert(0, [start_time, records[0][1]])

        if padEdges and self.latestRecord < end_time:
            records.append([end_time, records[-1][1]])

        if data_field.dataType == VariableDataType.NUMERIC and data_field.conversion != 1.:
            return [ (x[0], x[1] * data_field.conversion) for x in records]
        return records

    def latestPayload(self,
                      data_field: DeviceVariable):
        logging.debug(f"lastRecord() - Fetch {data_field.name}'s last record concerning device {self.name}")
        records = self.dbConnection.fetchRecords(device = self.device_id,
                                                variable = data_field.id,
                                                limit = 1)
        return records[0] if len(records) > 0 else []

    def run(self):
        self.__shut_down = self.api_version is None
        current_ip = "0.0.0.0"
        while not self.__shut_down: 
            if current_ip != self.ip_address:
                logging.info(f"run() - {self.name}'s IP address updated from {current_ip} to {self.ip_address}.")
                self.__tuya_connection = None
                current_ip = self.ip_address           
            logging.debug(f"run() - {self.name}, IP address: {current_ip}, online: {pingIP(current_ip)}, API: {self.api_version}, node ID: {self.node_id}, ID: {self.tuya_id}, key: {self.tuya_key}")
            ### check whether the device is online
            if not pingIP(current_ip):
                sleep(1)
                continue
            #
            #
            if self.__tuya_connection is None:
                try:
                    import tinytuya
                except Exception as e:
                    logging.error(f"Failed to initialize cloud connection {e}")
                    break
                
                self.__tuya_connection = tinytuya.OutletDevice(
                            dev_id=self.tuya_id,
                            address=current_ip,
                            local_key=self.tuya_key,
                            node_id  = self.node_id,
                            version=self.api_version)
       
            
            device_code = self.__tuya_connection.status()
            if 'Error' in device_code.keys():
                logging.warning(f"run() - {self.name}, code {device_code} ")
                sleep(30)
                continue
            logging.debug(f"run() - {self.name}, code {device_code} ")
            device_code = device_code['dps']
            for d_field in self.dataFields:
                if not f"{d_field.mapping_key}" in device_code.keys(): continue
                current_record = device_code[f"{d_field.mapping_key}"]
                latest_dev_record = self.latestPayload(data_field = d_field)
                if len(latest_dev_record) == 0: 
                    continue
                ref_time, ref_value = latest_dev_record
            
                logging.debug(f"run() - {self.name}, variable: {d_field.name}, key: {d_field.mapping_key}, latestRecord: {ref_value} @ {ref_time.strftime("%d.%m.%y %H:%M:%S")}, current_record {current_record}")
                if ref_value != current_record:
                    self.storeRecord( data_field = d_field,
                                      record_time = datetime.now(),
                                      value = current_record)
            sleep(30)
        logging.info(f"run() - Terminate monitoring of {self.name}")
    ### Copy all the data from the cloud which is parsed via the JSON device
    def copyFromJSONtoSqlite(self, json_device):
        ### Check whether the tuya id match
        if json_device.tuya_id != self.tuya_id: 
            return 0
        earliest = self.__last_json_backup
        copied = 0
        for json_var in json_device.data_fields:
            logging.debug(f"copyFromJSONtoSqlite() - JSON {json_var.name}")
            for sqlite_var in self.dataFields:
                if sqlite_var.name != json_var.name: continue
                for time, record in json_device.data_payload(field = json_var, earliest = earliest):
                    if not self.storeRecord( data_field = sqlite_var,
                                             record_time = time,
                                             value = record):
                        continue
                    copied+=1
                    if time > self.__last_json_backup: self.__last_json_backup = time
        if copied > 0:
            self.__last_json_backup = self.__last_json_backup - timedelta(minutes = 5)
        logging.info(f"copyFromJSONtoSqlite() - Copied {copied} records from json to sqlite for {self.name}")                   
        return copied

        

def getRunningThreads(thread_list):
    return len([0 for th in thread_list if th.is_alive()])



def setupSmartDevices(db_file: str, device_json: str = ""):
    dbObj = Database(db_file)
    devices = []

#    from dbConnection import ColumnDef, DataTypes
#    if dbObj.sqlDB.addTableColumn(tableName = "devices",
#                columns = [ColumnDef(name="parent_id", d_type= DataTypes.TEXT_TYPE, notNull = False),
#                            ColumnDef(name="node_id", d_type = DataTypes.TEXT_TYPE, notNull = False),
#                            ColumnDef(name="api_version", d_type = DataTypes.INT_TYPE, notNull = False)
#                ]) > 0:
#           
#       with open(device_json, 'r') as f:
#            payload = json.load(f)
#            for dev in payload:
#                dev_id = [ x for x in dbObj.sqlDB.fetchFromTable(tableName = "devices",
#                                                                columns=["id"],
#                                                                conditions=[f"uuid='{dev['uuid']}'"] )][0][0]
#                if "parent" in dev.keys():
#                    dbObj.sqlDB.updateRecord(tableName = "devices",
#                                            columns =["parent_id"],
#                                            record =[dev['parent']],
#                                            entry_id = dev_id)
#                if "node_id" in dev.keys():
#                    dbObj.sqlDB.updateRecord(tableName = "devices",
#                                            columns =["node_id"],
#                                            record =[dev['node_id']],
#                                            entry_id = dev_id)
# 
#                if dev["product_name"] in ["ZX-7952", "RF  \u6e29\u6e7f\u5ea6\u5b50\u8bbe\u5907", "ZX-7785"]:
#                    dbObj.sqlDB.updateRecord(tableName = "devices",
#                                            columns =["api_version"],
#                                            record =[35],
#                                            entry_id = dev_id)
#    
#
#    dbObj.sqlDB.addTableColumn(tableName = "record_variables",
#                               columns = [ColumnDef(name="dict_key", d_type = DataTypes.INT_TYPE, notNull=False)])
#    with open(device_json, 'r') as f:
#        payload = json.load(f)
#        for dev in payload:
#            for key, var in dev["mapping"].items():
#                name = var["code"]
#                logging.info(f" {name}, {key}")
#                var_id = [ x for x in dbObj.sqlDB.fetchFromTable(tableName = "record_variables",
#                                                                columns=["id"],
#                                                                conditions=[f"name='{name}'"] )][0][0]
#                dbObj.sqlDB.updateRecord(tableName="record_variables",
#                                        columns = ["dict_key"],
#                                        record = [key],
#                                        entry_id = var_id)
#       
#
#    
    for dev_id in dbObj.loadDevices(device_json):
        devices.append(SmartHomeDevice( db = dbObj, device_id = dev_id))

    ### Floating point values with one digit precision
    dbObj.defineConversion("va_temperature" , 0.1)
    dbObj.defineConversion("cur_voltage" , 0.1)
    ### Energy unit Wh -> kWh 
    dbObj.defineConversion("add_ele", 0.001)
    #### mA -> A 
    dbObj.defineConversion("cur_current", 0.001)
    ### W -> kW with one digit precision
    dbObj.defineConversion("cur_power", 0.0001)  
    return devices

def setupArgParser():
    from argparse import ArgumentParser
    from os import getenv
    parser = ArgumentParser(
                    prog='ReadTemperatureSensors',
                    description='Python API to read the TUYA temperature sensor data from the cloud') 
    parser.add_argument("--deviceJSON", help="JSON file where the TUYA device data is stored",
                                        default="devices.json")
    parser.add_argument("--dataBase", help="Directory where the JSON database is stored",
                        default=f"{getenv('PWD')}/data_records/records.db")
    parser.add_argument("--jsonRecords", help="Place where the data records from the cloud are located", 
                        default="/var/www/html/temperature_flat/records/")
    return parser



def modifiedTime(record_dir,
                 endings=['json'],
                selectMin = False):
    mod_times = sorted([getmtime(f"{record_dir}/{x}") for x in listdir(record_dir) if x[x.rfind(".")+ 1:] in endings])
    if len(mod_times) == 0:
        raise RuntimeError("modifiedTime() - There are no files wih {suffixes} in {record_dir}".format(
                suffixes = ",".join(endings), record_dir=record_dir))
    return datetime.fromtimestamp(mod_times[0 if selectMin else -1])

def checkCloudUpdate(sqlite_dev:list, 
                     device_json:str,
                     record_dir:str,
                     last_bkp:datetime):
    logging.debug(f"checkCloudUpdate() - Check wheher new cloud entries have been pushed to {record_dir}. Last update {last_bkp.strftime("%d.%m.%y %H:%M:%S")}")
    last_download = modifiedTime(record_dir = record_dir, selectMin = False)
    first_download = modifiedTime(record_dir = record_dir, selectMin = True)
    logging.debug(f"checkCloudUpdate() - Last modified: {last_download.strftime("%d.%m.%y %H:%M:%S")} - first update: {first_download.strftime("%d.%m.%y %H:%M:%S")}")
    
    if last_download <= last_bkp + timedelta(minutes=5):
        logging.debug(f"checkCloudUpdate() - No update has been found")
        return last_bkp

    if (last_download - first_download).total_seconds() > 5*60:
        logging.debug(f"checkCloudUpdate() - Ran exactly into the cloud update")
        return last_bkp
    from copy_from_json import copyFromJSONtoSqlite
    copyFromJSONtoSqlite(sqlite_dev = sqlite_dev,
                         device_json = device_json,
                         record_dir = record_dir)
    return last_download

if __name__ == "__main__":
    args = setupArgParser().parse_args()
    devices = setupSmartDevices(db_file = args.dataBase, device_json = args.deviceJSON)
    # import tinytuya
    # try:
    #     cloud = tinytuya.Cloud()
    # except Exception as e:
    #     logging.error(f"Failed to initialize cloud connection {e}")
    #     exit(1)
    
    cloud_time_stamp = modifiedTime(record_dir = args.jsonRecords,
                                    selectMin = False) 
    for dev in devices:
        dev.start()
    stop_file = f"{args.dataBase[ : args.dataBase.rfind("/")]}/stop_monitor.break"
    logging.info(f"sync_database - Run until abrupt signal arrives or '{stop_file}' appears")

    while getRunningThreads(devices) > 0:
        ## first try to check whether the stop break is set
        if exists(stop_file):
            logging.info("sync_database - Stop the script")
            for dev in devices: dev.shutDown()
            system(f"rm {stop_file}")
        
        cloud_time_stamp = checkCloudUpdate(sqlite_dev = devices,
                                            device_json = args.deviceJSON,
                                            record_dir = args.jsonRecords,
                                            last_bkp = cloud_time_stamp)
        try:
            sleep(60)
        except KeyboardInterrupt:
            for dev in devices:
                dev.shutDown()
            
    
    